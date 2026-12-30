"""
Signal History Router
─────────────────────
Public, read-only access to recorded scanner signals (table `signal_events`).

  GET /history/signals?date=YYYY-MM-DD&market=all|crypto|stocks|commodities
                      &scanner=all|waterfall|breakout&timeframe=all|15m|1h|2h|4h
                      &direction=all|bull|bear&limit=200
  GET /history/days?limit=30   → recent UTC dates that have signals, with counts
"""

import json
import logging
from datetime import date as date_cls, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.db_models import SignalEvent
from app.redis_client import get_redis

router = APIRouter()
logger = logging.getLogger(__name__)

_PRICE_CACHE_KEY = "history:prices"
_SPOT_TICKER = "https://data-api.binance.vision/api/v3/ticker/price"
_FUTURES_TICKER = "https://fapi.binance.com/fapi/v1/ticker/price"


async def _latest_prices() -> dict[str, dict[str, float]]:
    """{"spot": {SYMBOL: price}, "futures": {SYMBOL: price}}, cached 60s in Redis."""
    redis = await get_redis()
    cached = await redis.get(_PRICE_CACHE_KEY)
    if cached:
        return json.loads(cached)

    prices: dict[str, dict[str, float]] = {"spot": {}, "futures": {}}
    async with httpx.AsyncClient(timeout=8.0) as client:
        for key, url in (("spot", _SPOT_TICKER), ("futures", _FUTURES_TICKER)):
            pause_key = f"{_PRICE_CACHE_KEY}:pause:{key}"
            if await redis.get(pause_key):
                continue  # recently rate-limited / banned; don't extend the ban
            try:
                res = await client.get(url)
                res.raise_for_status()
                prices[key] = {t["symbol"]: float(t["price"]) for t in res.json()}
            except Exception as exc:  # noqa: BLE001
                logger.warning("history price fetch failed (%s): %s", key, exc)
                await redis.set(pause_key, "1", ex=600)

    if prices["spot"] or prices["futures"]:
        await redis.set(_PRICE_CACHE_KEY, json.dumps(prices), ex=60)
    return prices


def _last_price(prices: dict, market: str, symbol: str) -> float | None:
    # Crypto signals are computed on spot candles; stocks/commodities on futures perps.
    order = ("spot", "futures") if market == "crypto" else ("futures", "spot")
    for key in order:
        price = prices.get(key, {}).get(symbol)
        if price:
            return price
    return None

_MARKETS = {"crypto", "stocks", "commodities"}
_SCANNERS = {"waterfall", "breakout"}
_TIMEFRAMES = {"15m", "1h", "2h", "4h"}
_DIRECTIONS = {"bull", "bear"}


def _parse_day(value: str | None) -> date_cls:
    if not value:
        return datetime.utcnow().date()
    try:
        return date_cls.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")


def _row(e: SignalEvent, prices: dict) -> dict:
    last = _last_price(prices, e.market, e.symbol)
    change = None
    if last is not None and e.entry_price:
        change = round((last - e.entry_price) / e.entry_price * 100, 3)
    return {
        "lastPrice": last,
        # Raw % move since the signal fired; positive = price went up.
        "changePct": change,
        "scanner": e.scanner,
        "market": e.market,
        "symbol": e.symbol,
        "timeframe": e.timeframe,
        "signalType": e.signal_type,
        "label": e.label,
        "direction": e.direction,
        "entryPrice": e.entry_price,
        "strength": e.strength,
        "candleTime": e.candle_time.isoformat() + "Z",
        "detectedAt": e.detected_at.isoformat() + "Z",
    }


@router.get("/signals")
async def get_signal_history(
    date: str | None = Query(None, description="UTC date YYYY-MM-DD (default today)"),
    market: str = Query("all"),
    scanner: str = Query("all"),
    timeframe: str = Query("all"),
    direction: str = Query("all"),
    limit: int = Query(200, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    day = _parse_day(date)
    start = datetime.combine(day, datetime.min.time())
    end = start + timedelta(days=1)

    stmt = select(SignalEvent).where(
        SignalEvent.detected_at >= start, SignalEvent.detected_at < end
    )
    if market in _MARKETS:
        stmt = stmt.where(SignalEvent.market == market)
    if scanner in _SCANNERS:
        stmt = stmt.where(SignalEvent.scanner == scanner)
    if timeframe in _TIMEFRAMES:
        stmt = stmt.where(SignalEvent.timeframe == timeframe)
    if direction in _DIRECTIONS:
        stmt = stmt.where(SignalEvent.direction == direction)

    stmt = stmt.order_by(SignalEvent.detected_at.desc()).limit(limit)
    events = (await db.execute(stmt)).scalars().all()
    try:
        prices = await _latest_prices()
    except Exception as exc:  # noqa: BLE001
        logger.warning("history prices unavailable: %s", exc)
        prices = {}
    rows = [_row(e, prices) for e in events]

    return {
        "date": day.isoformat(),
        "count": len(rows),
        "bullish": sum(1 for r in rows if r["direction"] == "bull"),
        "bearish": sum(1 for r in rows if r["direction"] == "bear"),
        "signals": rows,
    }


@router.get("/days")
async def get_signal_days(
    limit: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
):
    day_col = cast(SignalEvent.detected_at, Date).label("day")
    stmt = (
        select(
            day_col,
            func.count().label("total"),
            func.count().filter(SignalEvent.direction == "bull").label("bullish"),
        )
        .group_by(day_col)
        .order_by(day_col.desc())
        .limit(limit)
    )
    result = await db.execute(stmt)
    return {
        "days": [
            {
                "date": r.day.isoformat(),
                "total": r.total,
                "bullish": r.bullish,
                "bearish": r.total - r.bullish,
            }
            for r in result
        ]
    }
