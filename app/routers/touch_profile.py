"""
Touch Profile Bell S/R v3 endpoints — Pro plan.

Supports both Crypto (Binance Spot) and US Stocks (Binance Futures TradFi Perps)
via `?market=crypto|stocks`.
Scans 15m, 1h, 2h, 4h, 8h, 1d, 1w resistance & support touch points with
HTF Daily EMA (20/50/200) bias, Yesterday/Today H/L, and 2-Day Avg Pivot.
"""

import json
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query

from app.redis_client import get_redis
from app.services.auth import require_plan
from app.services.touch_profile_strategy import (
    SUPPORTED_INTERVALS,
    run_touch_profile_single,
)
from app.utils.stock_symbols import STOCK_SYMBOLS
from app.utils.symbols import SYMBOLS

router = APIRouter()
logger = logging.getLogger(__name__)

TP_CRYPTO_KEY = "touch_profile:{symbol}:{interval}"
TP_STOCKS_KEY = "touch_profile:stocks:{symbol}:{interval}"
TP_TTL = 900  # 15 minutes
DEFAULT_INTERVAL = "1h"

_SIGNAL_PRIORITY = {
    "SUPPORT_TOUCH": 0,
    "RESISTANCE_TOUCH": 1,
    "NEAR_SUPPORT": 2,
    "NEAR_RESISTANCE": 3,
    "WAIT": 4,
}


def _norm_interval(interval: str) -> str:
    return interval if interval in SUPPORTED_INTERVALS else DEFAULT_INTERVAL


def _norm_market(market: str) -> str:
    return "stocks" if market == "stocks" else "crypto"


def _market_cfg(market: str):
    mkt = _norm_market(market)
    if mkt == "stocks":
        return mkt, STOCK_SYMBOLS, TP_STOCKS_KEY
    return mkt, SYMBOLS, TP_CRYPTO_KEY


async def _get_cached_for_interval(interval: str, market: str) -> List[dict]:
    _, syms, tpl = _market_cfg(market)
    redis = await get_redis()
    pipe = redis.pipeline()
    for sym in syms:
        pipe.get(tpl.format(symbol=sym, interval=interval))
    results = await pipe.execute()
    return [json.loads(r) for r in results if r]


@router.get("/", response_model=List[dict])
async def list_touch_profile(
    interval: str = Query(DEFAULT_INTERVAL),
    market: str = Query("crypto"),
    _principal=Depends(require_plan("pro")),
):
    """Latest cached Touch Profile S/R scan for all symbols on `interval` & `market` (Pro)."""
    iv = _norm_interval(interval)
    rows = await _get_cached_for_interval(iv, market)
    rows.sort(
        key=lambda r: (
            _SIGNAL_PRIORITY.get(r.get("signal", "WAIT"), 4),
            -(r.get("active_level") or {}).get("strength", 0),
        )
    )
    return rows


@router.get("/touches", response_model=List[dict])
async def active_touches(
    interval: str = Query(DEFAULT_INTERVAL),
    market: str = Query("crypto"),
    include_near: bool = Query(True),
    _principal=Depends(require_plan("pro")),
):
    """Symbols actively touching (or near) Support/Resistance on `interval` (Pro)."""
    iv = _norm_interval(interval)
    rows = await _get_cached_for_interval(iv, market)
    allowed = {"SUPPORT_TOUCH", "RESISTANCE_TOUCH"}
    if include_near:
        allowed |= {"NEAR_SUPPORT", "NEAR_RESISTANCE"}

    filtered = [r for r in rows if r.get("signal") in allowed]
    filtered.sort(
        key=lambda r: (
            _SIGNAL_PRIORITY.get(r.get("signal", "WAIT"), 4),
            -(1 if (r.get("active_level") or {}).get("ema_confluence") else 0),
            -(r.get("active_level") or {}).get("strength", 0),
        )
    )
    return filtered


@router.get("/matrix", response_model=List[dict])
async def multi_tf_touch_matrix(
    market: str = Query("crypto"),
    _principal=Depends(require_plan("pro")),
):
    """Cross-timeframe summary (15m, 1h, 2h, 4h, 8h, 1d, 1w) for all symbols (Pro)."""
    mkt, syms, tpl = _market_cfg(market)
    redis = await get_redis()
    pipe = redis.pipeline()
    for sym in syms:
        for iv in SUPPORTED_INTERVALS:
            pipe.get(tpl.format(symbol=sym, interval=iv))
    raw = await pipe.execute()

    n_ivs = len(SUPPORTED_INTERVALS)
    out: List[dict] = []
    for idx, sym in enumerate(syms):
        chunk = raw[idx * n_ivs : (idx + 1) * n_ivs]
        tfs: dict[str, dict] = {}
        price = None
        htf = None
        touch_count = 0
        for iv, item in zip(SUPPORTED_INTERVALS, chunk):
            if not item:
                continue
            doc = json.loads(item)
            if price is None:
                price = doc.get("price")
            if htf is None:
                htf = doc.get("htf")
            sig = doc.get("signal", "WAIT")
            if sig in ("SUPPORT_TOUCH", "RESISTANCE_TOUCH"):
                touch_count += 1
            act = doc.get("active_level")
            tfs[iv] = {
                "signal": sig,
                "level_price": act.get("price") if act else None,
                "level_type": act.get("type") if act else None,
                "strength_pct": act.get("strength_pct") if act else None,
                "touches": act.get("touches") if act else None,
                "ema_confluence": act.get("ema_confluence") if act else False,
                "dist_pct": act.get("dist_pct") if act else None,
            }
        if tfs:
            out.append({
                "symbol": sym,
                "market": mkt,
                "price": price,
                "htf": htf,
                "active_tf_touches": touch_count,
                "timeframes": tfs,
            })

    out.sort(key=lambda r: r.get("active_tf_touches", 0), reverse=True)
    return out


@router.get("/{symbol}", response_model=dict)
async def get_touch_profile(
    symbol: str,
    interval: str = Query(DEFAULT_INTERVAL),
    market: str = Query("crypto"),
    _principal=Depends(require_plan("pro")),
):
    """Full Touch Profile S/R + POC + HTF EMA + daily levels for one symbol (Pro)."""
    sym = symbol.upper()
    iv = _norm_interval(interval)
    mkt, _, tpl = _market_cfg(market)
    redis = await get_redis()

    key = tpl.format(symbol=sym, interval=iv)
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)

    result = await run_touch_profile_single(sym, iv, market=mkt)
    if not result:
        raise HTTPException(
            status_code=503,
            detail=f"Insufficient data for touch profile ({sym} {mkt} {iv})",
        )

    await redis.set(key, json.dumps(result), ex=TP_TTL)
    return result
