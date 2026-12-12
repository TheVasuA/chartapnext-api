"""
Waterfall Trend Signals Router
──────────────────────────────
Reads pre-scanned 5-minute Waterfall Trend signals from Redis:
  - GET /waterfall/signals?market=all|crypto|stocks&timeframe=all|15m|1h|2h|4h&signal=all|blue_dot|strong_green|purple_dot|strong_red&max_bars=10
"""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Query

from app.redis_client import get_redis

router = APIRouter()
logger = logging.getLogger(__name__)

_CACHE_KEYS = {
    "crypto": "waterfall:signals:crypto",
    "stocks": "waterfall:signals:stocks",
    "all": "waterfall:signals:all",
}


@router.get("/signals")
async def get_waterfall_signals(
    market: str = Query("all"),
    timeframe: str = Query("all"),
    signal: str = Query("all"),
    max_bars: Optional[int] = Query(None, ge=0, le=150),
):
    """Return latest Redis-cached Waterfall Trend signals."""
    mkt = market.lower() if market.lower() in _CACHE_KEYS else "all"
    redis = await get_redis()
    raw = await redis.get(_CACHE_KEYS[mkt])

    if not raw:
        return {
            "signals": [],
            "scannedCount": 0,
            "timestamp": None,
            "source": "cold",
        }

    payload = json.loads(raw)
    rows = payload.get("signals", [])

    if timeframe != "all":
        rows = [r for r in rows if r.get("timeframe") == timeframe]
    if signal != "all":
        rows = [r for r in rows if r.get("signalType") == signal]
    if max_bars is not None:
        rows = [r for r in rows if r.get("barsAgo", 999) <= max_bars]

    return {
        "signals": rows,
        "count": len(rows),
        "scannedCount": payload.get("scannedCount", 0),
        "timestamp": payload.get("timestamp"),
        "source": "redis",
    }
