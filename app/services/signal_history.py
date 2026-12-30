"""
Signal History
──────────────
Persists each newly detected scanner signal (Waterfall Trend + Consolidation
Breakout) to PostgreSQL so the website can publish daily signal pages and
track how signals performed after they fired.

Scanner results in Redis expire after ~10 minutes; this table is the only
durable record. Inserts are idempotent: one row per
(scanner, market, symbol, timeframe, signal_type, candle_time), and the first
detection wins, so `entry_price` is the price when the signal first appeared.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.dialects.postgresql import insert

from app.database import task_session
from app.models.db_models import SignalEvent

logger = logging.getLogger(__name__)

_BULLISH_WATERFALL = {"blue_dot", "strong_green"}
_MAX_CANDLE_AGE = timedelta(days=3)


def _ms_to_dt(ms) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError):
        return None


def _waterfall_rows(signals: list[dict]) -> list[dict]:
    rows = []
    for s in signals:
        # Only freshly formed / just-closed signals, same rule as Telegram alerts.
        if s.get("barsAgo", 99) > 1:
            continue
        candle_time = _ms_to_dt(s.get("candleTime"))
        price = s.get("price")
        if candle_time is None or price in (None, "N/A") or _is_stale(candle_time):
            continue
        sig_type = str(s.get("signalType") or "")
        rows.append({
            "scanner": "waterfall",
            "market": s.get("market") or "crypto",
            "symbol": s["symbol"],
            "timeframe": s.get("timeframe") or "",
            "signal_type": sig_type,
            "label": s.get("label") or sig_type,
            "direction": "bull" if sig_type in _BULLISH_WATERFALL else "bear",
            "entry_price": float(price),
            "strength": float(s.get("value") or 0.0),
            "candle_time": candle_time,
        })
    return rows


def _is_stale(candle_time: datetime) -> bool:
    # Delisted / halted symbols can report "signals" on candles months old.
    return candle_time < datetime.utcnow() - _MAX_CANDLE_AGE


def _breakout_rows(signals: list[dict]) -> list[dict]:
    rows = []
    for s in signals:
        candle_time = _ms_to_dt(s.get("candleTime"))
        price = s.get("close")
        if candle_time is None or price is None or _is_stale(candle_time):
            continue
        sig = str(s.get("signal") or "").upper()
        if sig not in ("BUY", "SELL"):
            continue
        rows.append({
            "scanner": "breakout",
            "market": s.get("market") or "crypto",
            "symbol": s["symbol"],
            "timeframe": s.get("timeframe") or "",
            "signal_type": sig.lower(),
            "label": "Breakout Buy" if sig == "BUY" else "Breakdown Sell",
            "direction": "bull" if sig == "BUY" else "bear",
            "entry_price": float(price),
            "strength": float(s.get("pctFromEma") or 0.0),
            "candle_time": candle_time,
        })
    return rows


async def _insert(rows: list[dict]) -> int:
    if not rows:
        return 0
    now = datetime.utcnow()
    for r in rows:
        r["detected_at"] = now
    async with task_session() as db:
        stmt = (
            insert(SignalEvent)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_signal_event")
            .returning(SignalEvent.id)
        )
        result = await db.execute(stmt)
        inserted = len(result.fetchall())
        await db.commit()
        return inserted


async def record_waterfall_signals(signals: list[dict]) -> int:
    """Store new waterfall signals. Never raises; history must not break alerts."""
    try:
        return await _insert(_waterfall_rows(signals))
    except Exception as exc:  # noqa: BLE001
        logger.error("record_waterfall_signals failed: %s", exc)
        return 0


async def record_breakout_signals(signals: list[dict]) -> int:
    """Store new consolidation breakout signals. Never raises."""
    try:
        return await _insert(_breakout_rows(signals))
    except Exception as exc:  # noqa: BLE001
        logger.error("record_breakout_signals failed: %s", exc)
        return 0
