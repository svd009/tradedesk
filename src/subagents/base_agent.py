"""
base_agent.py
──────────────
Shared agentic loop logic inherited by all 5 TradeDesk subagents.

Why a base class?
  All 5 subagents follow the same fundamental loop:
    1. Receive a task
    2. Call tools to gather evidence
    3. Return a structured JSON finding
  The only differences are: which tools they have access to, what
  system prompt they use, and what JSON schema they return.

  Putting the loop in a base class means each subagent is ~80 lines
  of focused domain logic rather than 200 lines of repeated boilerplate.
  This is the same separation of concerns pattern used in the
  Introduction to Subagents course.

Context isolation:
  Each subagent instantiates its own ModelClient — meaning each one
  gets a completely fresh API call with no shared message history.
  This is what makes them true subagents rather than a single agent
  with multiple roles: their contexts are isolated by construction,
  not by convention.
"""

import json
from src.client.model_client import ModelClient, read_usage
from src.mcp_server.market_tools import MarketToolExecutor


class BaseAgent:
    """
    Base class for all TradeDesk subagents.

    Subclasses must implement:
      - SYSTEM_PROMPT: str
      - TOOLS: list of tool schemas this agent has access to
      - agent_name: str (for logging)
      - run(ticker, **kwargs) -> dict
    """

    SYSTEM_PROMPT = ""
    TOOLS = []
    # Output cap for this agent's calls. None uses MAX_TOKENS_SUBAGENT from
    # config. You only pay for tokens actually generated, so a higher cap
    # costs nothing unless the model needs the room.
    MAX_OUTPUT_TOKENS = None
    agent_name = "BaseAgent"

    def __init__(self, executor: MarketToolExecutor):
        self.client = ModelClient()
        self.executor = executor
        # Running token total for this agent's whole tool loop.
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    def _record_usage(self, response):
        used = read_usage(response)
        self.usage["input_tokens"] += used["input_tokens"]
        self.usage["output_tokens"] += used["output_tokens"]
        self.usage["calls"] += 1

    def _run_loop(self, user_message: str, use_web_search: bool = False,
                  verbose: bool = True) -> str:
        """
        Core agentic tool-use loop.

        Runs until Claude stops requesting tools (stop_reason != "tool_use")
        or until a safety limit of 8 turns is reached.

        Args:
            user_message:    The task description sent to this subagent
            use_web_search:  Include the native web_search tool
            verbose:         Print tool calls to console

        Returns:
            Claude's final text response (the subagent's structured finding)
        """
        from src.mcp_server.market_tools import WEB_SEARCH_TOOL

        tools = list(self.TOOLS)
        if use_web_search:
            tools.append(WEB_SEARCH_TOOL)

        messages = [{"role": "user", "content": user_message}]
        # 6 gives comfortable room for 2-3 tool calls plus a final answer,
        # while still capping worst-case latency below the original 8.
        # Critically: exhausting this limit no longer means losing the
        # signal entirely (see the fallback call below) — 6 vs 4 vs 8 now
        # only affects speed, not whether this agent produces a real answer.
        max_turns = 6

        for turn in range(max_turns):
            response = self.client.create_message(
                model="fast",
                messages=messages,
                system=self.SYSTEM_PROMPT,
                tools=tools if tools else None,
                max_tokens=self.MAX_OUTPUT_TOKENS,
            )
            self._record_usage(response)

            # ── Tool use requested ────────────────────────────────
            if response.stop_reason == "tool_use":
                tool_use_blocks = [b for b in response.content if b.type == "tool_use"]
                messages.append({"role": "assistant", "content": response.content})

                tool_results = []
                for block in tool_use_blocks:
                    if verbose:
                        print(f"    [{self.agent_name}] → {block.name}"
                              f"({json.dumps(block.input)[:60]}...)")

                    # web_search is handled natively by the API — its result
                    # comes back automatically in the next response, so we
                    # don't need to execute it ourselves
                    if block.name == "web_search":
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": "Web search executed by API.",
                        })
                    else:
                        result_json = self.executor.execute(block.name, block.input)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result_json,
                        })

                messages.append({"role": "user", "content": tool_results})

            # ── Final answer ──────────────────────────────────────
            else:
                if response.stop_reason == "max_tokens":
                    print(f"  [agents] {type(self).__name__} hit its output cap; the answer may be cut off")
                return "".join(
                    block.text for block in response.content
                    if hasattr(block, "text")
                )

        # Turns exhausted without a natural final answer. Rather than
        # silently losing this agent's entire signal (the old behavior —
        # a bare error with nothing usable), force one last call with NO
        # tools offered, so the model has no choice but to synthesize a
        # real structured answer from whatever it already gathered across
        # the tool calls made so far. Worse than a clean finish, but far
        # better than the signal going dark.
        if verbose:
            print(f"    [{self.agent_name}] ⚠ hit turn limit, forcing final answer from partial data")
        # The final call goes out with NO tools, so it can't loop again. AWS
        # Bedrock's Converse API rejects a request that has toolUse/toolResult
        # blocks in the history but no toolConfig, which used to turn this
        # fallback into an exception (the agent then showed as "not
        # available"). So the gathered data is passed as plain text instead.
        fallback_response = self.client.create_message(
            model="fast",
            messages=[{
                "role": "user",
                "content": user_message
                    + "\n\n<gathered_data>\n" + self._transcript_of_tool_results(messages)
                    + "\n</gathered_data>\n\n"
                    + "You're out of tool calls. Answer now with your best assessment "
                      "based only on the gathered data above, in the exact JSON format "
                      "from your system prompt. If some fields are genuinely unknown, "
                      "use null rather than guessing, but still return complete, valid JSON.",
            }],
            system=self.SYSTEM_PROMPT,
            tools=None,  # no tools: forces a text answer, can't loop further
            max_tokens=self.MAX_OUTPUT_TOKENS,
        )
        self._record_usage(fallback_response)
        return "".join(
            block.text for block in fallback_response.content
            if hasattr(block, "text")
        )

    @staticmethod
    def _transcript_of_tool_results(messages: list, per_result_chars: int = 4000) -> str:
        """Plain-text copy of every tool call and its result so far."""
        lines = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    text = block.get("content")
                    text = text if isinstance(text, str) else json.dumps(text, default=str)
                    lines.append(f"[tool result]\n{text[:per_result_chars]}")
                elif getattr(block, "type", None) == "tool_use":
                    lines.append(f"[tool call] {getattr(block, 'name', '')}"
                                 f"({json.dumps(getattr(block, 'input', {}), default=str)[:300]})")
        return "\n\n".join(lines) or "(no data was gathered)"

    def _parse_json(self, raw: str) -> dict:
        """
        Safely parse JSON from agent output, and attach this agent's
        token usage under "_usage" (every agent calls this exactly once,
        right after its tool loop, so it is the one shared place to do it).
        """
        result = self._parse_json_text(raw)
        if result.get("parse_error") and raw and raw.strip():
            result = self._repair_json(raw) or result
        result["_usage"] = {**self.usage, "model": self.client.model_id_for("fast")}
        return result

    def _repair_json(self, raw: str):
        """
        One cheap retry when an answer isn't valid JSON. The usual causes are
        an unescaped quote inside a string (a headline like: says "record
        demand") or an answer cut off by the output cap. The model is shown
        its own answer and asked for the same content as one valid object.
        Returns the parsed dict, or None if the retry fails too.
        """
        try:
            response = self.client.create_message(
                model="fast",
                messages=[{
                    "role": "user",
                    "content": "Your previous answer was not valid JSON, so it could not be read.\n\n"
                               "<previous_answer>\n" + raw[:12000] + "\n</previous_answer>\n\n"
                               "Return the same analysis as ONE valid JSON object in the exact format from "
                               "your system prompt. Escape any double quotes inside string values, keep "
                               "strings short, and if the answer was cut off, finish the remaining fields "
                               "briefly (use null if unknown). Return only the JSON object, nothing else.",
                }],
                system=self.SYSTEM_PROMPT,
                tools=None,
                max_tokens=max(self.MAX_OUTPUT_TOKENS or 0, 2500),
            )
            self._record_usage(response)
            fixed_raw = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
            fixed = self._parse_json_text(fixed_raw)
            if fixed.get("parse_error"):
                print(f"  [agents] {type(self).__name__} JSON repair failed too")
                return None
            print(f"  [agents] {type(self).__name__} answer repaired into valid JSON")
            return fixed
        except Exception as e:
            print(f"  [agents] {type(self).__name__} JSON repair call failed: {type(e).__name__}: {str(e)[:200]}")
            return None

    def _parse_json_text(self, raw: str) -> dict:
        """
        Safely parse JSON from agent output.
        Strips markdown code fences if present.
        """
        text = raw.strip()
        # Strip ```json ... ``` or ``` ... ``` fences
        if "```" in text:
            import re
            # Extract content between first ``` and last ```
            match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
            if match:
                text = match.group(1)
        # Models sometimes add a sentence before or after the JSON object.
        # Fall back to the outermost {...} span when the whole text isn't JSON.
        if not text.startswith("{") and "{" in text and "}" in text:
            text = text[text.index("{"): text.rindex("}") + 1]
        elif text.startswith("{") and not text.endswith("}") and "}" in text:
            text = text[: text.rindex("}") + 1]
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                # Syntactically valid JSON, but not the object shape every
                # downstream consumer assumes (a list, a bare string, a
                # number). This was a real bug: it flowed through
                # unprotected and crashed code that assumed every finding
                # was always a dict.
                return {"raw_output": raw, "parse_error": True,
                        "error": f"Model returned valid JSON but not an object (got {type(parsed).__name__})"}
            return parsed
        except json.JSONDecodeError:
            print(f"  [agents] {type(self).__name__} returned text that isn't valid JSON "
                  f"({len(raw or '')} chars, ends with: {(raw or '')[-80:]!r})")
            return {"raw_output": raw, "parse_error": True}
