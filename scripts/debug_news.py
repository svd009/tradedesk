"""
debug_news.py
─────────────
Runs ONLY the News agent for one ticker and prints exactly what happens,
so a "News: Not available" result can be traced to its real cause.

Run from the project folder (uses the same .env as the app):

    python scripts/debug_news.py NVDA

Cost: about 1 cent (one News agent run on Haiku, two Tavily searches).
Prints no API keys, only whether each one is set.
"""

import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402  (loads .env)
from src.mcp_server.market_tools import MarketToolExecutor  # noqa: E402
from src.subagents.news_agent import NewsAgent  # noqa: E402

ticker = (sys.argv[1] if len(sys.argv) > 1 else "NVDA").upper()


def line(title):
    print(f"\n── {title} " + "─" * max(0, 60 - len(title)))


line("1. Settings")
print("TAVILY_API_KEY set:", bool(os.getenv("TAVILY_API_KEY")))
print("Model provider:", getattr(config, "MODEL_PROVIDER", os.getenv("MODEL_PROVIDER", "unknown")))

line("2. Tavily search on its own")
executor = MarketToolExecutor()
t0 = time.time()
raw_search = executor.execute("search_market_news", {"query": f"{ticker} earnings analyst rating"})
search = json.loads(raw_search)
print(f"took {time.time() - t0:.1f}s")
if search.get("error"):
    print("SEARCH ERROR:", search["error"])
else:
    results = search.get("results", [])
    print(f"{len(results)} results")
    for r in results[:3]:
        print(" -", (r.get("title") or "")[:90], "|", r.get("published_date") or r.get("published") or "")

line("3. Full News agent run")
agent = NewsAgent(executor)
t0 = time.time()
try:
    result = agent.run(ticker, company_name=ticker, verbose=True)
    print(f"\ntook {time.time() - t0:.1f}s")
    if result.get("parse_error"):
        raw = result.get("raw_output") or ""
        print("PARSE ERROR: the model's answer wasn't valid JSON.")
        print(f"answer length: {len(raw)} characters")
        print("first 400 chars:\n", raw[:400])
        print("last 400 chars:\n", raw[-400:])
        print("\nIf the answer stops mid-JSON, it hit the output token cap (MAX_TOKENS_SUBAGENT in config.py).")
    else:
        print("OK. sentiment_label:", result.get("sentiment_label"))
        print("summary:", (result.get("summary") or "")[:300])
except Exception:
    print(f"\nEXCEPTION after {time.time() - t0:.1f}s:")
    traceback.print_exc()
