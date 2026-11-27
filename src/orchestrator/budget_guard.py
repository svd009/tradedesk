"""
budget_guard.py
────────────────
A spending cap for the whole app: a limit on how many FRESH analyses may run
per day and per month, counted across every visitor and every server.

Why this exists
  The per-visitor rate limiter (rate_limiter.py) paces one person, and the
  concurrency cap (concurrency_limiter.py) bounds how many analyses run at the
  same moment. Neither limits the TOTAL number of analyses. Every fresh
  analysis costs real money, so without this a busy day, or many visitors each
  using their own allowance, has no ceiling.

What it counts
  Only fresh analyses (real model work). A result served from the cache costs
  nothing and is never counted. A portfolio of N stocks counts as N.
  It stores a plain count, never money or tokens.

Where the count lives
  In the same DynamoDB table as everything else, under a reserved partition
  (__BUDGET__), so every copy of the app that shares the table also shares the
  cap. The count is raised with one all-or-nothing database transaction, so two
  analyses starting at the same instant can never both slip past the limit.
  If DynamoDB cannot be reached, a per-process counter takes over, so the cap
  still holds on each server.

Limits are set in config.py (or by environment variables):
  DAILY_FRESH_ANALYSIS_CAP    new analyses per day     (0 = no daily cap)
  MONTHLY_FRESH_ANALYSIS_CAP  new analyses per month   (0 = no monthly cap)
Days and months follow US Eastern time, the same clock the app displays.
"""

import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

from config import DAILY_FRESH_ANALYSIS_CAP, MONTHLY_FRESH_ANALYSIS_CAP
from src.orchestrator import storage

_PARTITION = "__BUDGET__"
_ET = ZoneInfo("America/New_York")

# Shown to visitors. Deliberately says nothing about money or limits.
USER_MESSAGE = (
    "New analyses are paused for now to keep this free demo sustainable. "
    "Recently analysed stocks may still be available. Please try again later."
)


class BudgetExceeded(Exception):
    """The daily or monthly limit on fresh analyses has been reached."""


_mem_lock = threading.Lock()
_mem_counts: dict = {}


def _keys(now: datetime = None) -> tuple:
    local = (now or datetime.now(_ET)).astimezone(_ET)
    return f"day#{local:%Y-%m-%d}", f"month#{local:%Y-%m}"


def _caps() -> tuple:
    return max(0, int(DAILY_FRESH_ANALYSIS_CAP or 0)), max(0, int(MONTHLY_FRESH_ANALYSIS_CAP or 0))


def _table_or_none():
    """The shared DynamoDB table, or None if it cannot be used right now."""
    try:
        return storage._get_table()
    except Exception as e:  # FAIL_ON_STORAGE_ERROR raises; the guard must still work
        print(f"  [budget] DynamoDB unavailable ({e}), using an in-memory counter")
        return None


def _reserve_in_memory(day_key, month_key, units, day_cap, month_cap):
    with _mem_lock:
        day_used = _mem_counts.get(day_key, 0)
        month_used = _mem_counts.get(month_key, 0)
        if (day_cap and day_used + units > day_cap) or (month_cap and month_used + units > month_cap):
            raise BudgetExceeded("Fresh-analysis limit reached.")
        _mem_counts[day_key] = day_used + units
        _mem_counts[month_key] = month_used + units


def _update(table, key: str, units: int, cap: int) -> dict:
    update = {
        "TableName": table.name,
        "Key": {"ticker": _PARTITION, "window_sig": key},
        "UpdateExpression": "ADD fresh_count :units",
        "ExpressionAttributeValues": {":units": units},
    }
    if cap:
        # Allowed only while there is still room for these units.
        update["ConditionExpression"] = "attribute_not_exists(fresh_count) OR fresh_count <= :limit"
        update["ExpressionAttributeValues"][":limit"] = cap - units
    return {"Update": update}


def reserve(units: int = 1, now: datetime = None):
    """
    Claim `units` fresh analyses against today's and this month's limits.
    Raises BudgetExceeded if either limit would be passed; nothing is
    counted in that case. Call it immediately before doing real work.
    """
    units = max(1, int(units))
    day_cap, month_cap = _caps()
    if not day_cap and not month_cap:
        return
    if (day_cap and units > day_cap) or (month_cap and units > month_cap):
        raise BudgetExceeded("Request is larger than the whole limit.")

    day_key, month_key = _keys(now)
    table = _table_or_none()
    if table is None:
        _reserve_in_memory(day_key, month_key, units, day_cap, month_cap)
        return

    try:
        # One transaction: both counters move together or neither does.
        table.meta.client.transact_write_items(TransactItems=[
            _update(table, day_key, units, day_cap),
            _update(table, month_key, units, month_cap),
        ])
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        reasons = e.response.get("CancellationReasons", []) or []
        if code == "TransactionCanceledException" and any(
            r.get("Code") == "ConditionalCheckFailed" for r in reasons
        ):
            raise BudgetExceeded("Fresh-analysis limit reached.") from e
        print(f"  [budget] DynamoDB counter failed ({code}), using an in-memory counter")
        _reserve_in_memory(day_key, month_key, units, day_cap, month_cap)
    except Exception as e:
        print(f"  [budget] DynamoDB counter failed ({e}), using an in-memory counter")
        _reserve_in_memory(day_key, month_key, units, day_cap, month_cap)


def status(now: datetime = None) -> tuple:
    """(fresh analyses today, fresh analyses this month). Read-only."""
    day_key, month_key = _keys(now)
    table = _table_or_none()
    if table is None:
        with _mem_lock:
            return _mem_counts.get(day_key, 0), _mem_counts.get(month_key, 0)
    counts = []
    for key in (day_key, month_key):
        item = table.get_item(Key={"ticker": _PARTITION, "window_sig": key}).get("Item")
        counts.append(int(item["fresh_count"]) if item else 0)
    return counts[0], counts[1]
