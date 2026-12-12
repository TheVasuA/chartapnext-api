"""
Waterfall Trend Signal Strategy
───────────────────────────────
Mirrors the exact D3 WaterfallChart signal logic for backend 5-minute scanning:
  - blue_dot     : 4 consecutive negative bars followed by 1 positive bar
  - strong_green : blue_dot + lastTwoPositiveSum > lastThreeNegativeSum
  - purple_dot   : 5 consecutive positive bars followed by 1 negative bar
  - strong_red   : purple_dot + lastTwoPositiveSum > lastThreeNegativeSum
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from app.services.market_data import get_ohlcv_multi

logger = logging.getLogger(__name__)

SUPPORTED_INTERVALS = ("15m", "1h", "2h", "4h")
CANDLE_LIMIT = 150

SIGNAL_LABELS = {
    "blue_dot": "Blue Dot (Upside Reversal)",
    "strong_green": "Strong Upside Green",
    "purple_dot": "Purple Dot (Downside Reversal)",
    "strong_red": "Strong Reversal Red",
}


def compute_waterfall_series(candles: List[dict]) -> List[dict]:
    """Compute rolling waterfall values from OHLCV candle dicts."""
    recent_closes: List[float] = []
    series: List[dict] = []

    for c in candles:
        close = float(c.get("close", 0) or 0)
        open_time = int(c.get("open_time", 0) or 0)
        recent_closes.append(close)
        if len(recent_closes) > 9:
            recent_closes.pop(0)

        waterfall: Optional[float] = None
        if len(recent_closes) == 9:
            rolling_avg_current = sum(recent_closes[-4:]) / 4.0
            rolling_avg_sixth = sum(recent_closes[-9:-5]) / 4.0
            rolling_avg_fourth = sum(recent_closes[-7:-3]) / 4.0
            if rolling_avg_fourth:
                waterfall = -((rolling_avg_sixth - rolling_avg_current) / rolling_avg_fourth) * 100.0

        series.append({
            "open_time": open_time,
            "close": close,
            "value": waterfall if waterfall is not None else 0.0,
        })

    return series[-CANDLE_LIMIT:]


def detect_waterfall_signals(series: List[dict]) -> List[dict]:
    """Detect all 4 waterfall reversal/momentum signals on a chronological series."""
    if not series:
        return []

    ordered = sorted(series, key=lambda d: d["open_time"])
    cumulative = 0.0
    wf_data = []
    for d in ordered:
        prev_cum = cumulative
        cumulative += d["value"]
        wf_data.append({
            **d,
            "prevCumulative": prev_cum,
            "cumulative": cumulative,
        })

    total = len(wf_data)
    signals: List[dict] = []

    for i, d in enumerate(wf_data):
        bars_ago = total - 1 - i
        val = d["value"]
        candle_iso = datetime.fromtimestamp(d["open_time"] / 1000.0, tz=timezone.utc).isoformat()

        # Bullish Reversal: 4 negative bars -> 1 positive bar (Blue Dot)
        if (
            i >= 4
            and wf_data[i - 4]["value"] < 0
            and wf_data[i - 3]["value"] < 0
            and wf_data[i - 2]["value"] < 0
            and wf_data[i - 1]["value"] < 0
            and val > 0
        ):
            signals.append({
                "type": "blue_dot",
                "barsAgo": bars_ago,
                "candleTime": d["open_time"],
                "date": candle_iso,
                "value": val,
                "cumulative": d["cumulative"],
                "price": d["close"],
            })

            last_two_pos = (
                (abs(wf_data[i - 1]["value"]) * 1.2 if wf_data[i - 1]["value"] else 0.0)
                + (abs(val) * 1.2 if val else 0.0)
            )
            last_three_neg = (
                (abs(abs(wf_data[i - 2]["value"]) - abs(wf_data[i - 1]["value"])) if i >= 5 and wf_data[i - 5]["value"] else 0.0)
                + (abs(abs(wf_data[i - 3]["value"]) - abs(wf_data[i - 2]["value"])) if wf_data[i - 4]["value"] else 0.0)
                + (abs(abs(wf_data[i - 4]["value"]) - abs(wf_data[i - 3]["value"])) if wf_data[i - 3]["value"] else 0.0)
            )

            if last_two_pos > last_three_neg:
                signals.append({
                    "type": "strong_green",
                    "barsAgo": bars_ago,
                    "candleTime": d["open_time"],
                    "date": candle_iso,
                    "value": val,
                    "cumulative": d["cumulative"],
                    "price": d["close"],
                })

        # Bearish Reversal: 5 positive bars -> 1 negative bar (Purple Dot)
        if (
            i >= 5
            and wf_data[i - 5]["value"] > 0
            and wf_data[i - 4]["value"] > 0
            and wf_data[i - 3]["value"] > 0
            and wf_data[i - 2]["value"] > 0
            and wf_data[i - 1]["value"] > 0
            and val < 0
        ):
            signals.append({
                "type": "purple_dot",
                "barsAgo": bars_ago,
                "candleTime": d["open_time"],
                "date": candle_iso,
                "value": val,
                "cumulative": d["cumulative"],
                "price": d["close"],
            })

            last_two_pos = (
                (abs(wf_data[i - 2]["value"] - wf_data[i - 1]["value"]) if wf_data[i - 2]["value"] else 0.0)
                + (abs(wf_data[i - 1]["value"] - val) if wf_data[i - 1]["value"] else 0.0)
            )
            last_three_neg = (
                (abs(wf_data[i - 3]["value"] - wf_data[i - 4]["value"]) if wf_data[i - 5]["value"] else 0.0)
                + (abs(wf_data[i - 4]["value"] - wf_data[i - 5]["value"]) if wf_data[i - 4]["value"] else 0.0)
                + (abs(wf_data[i - 5]["value"] - wf_data[i - 6]["value"]) if i >= 6 and wf_data[i - 3]["value"] else 0.0)
            )

            if last_two_pos > last_three_neg:
                signals.append({
                    "type": "strong_red",
                    "barsAgo": bars_ago,
                    "candleTime": d["open_time"],
                    "date": candle_iso,
                    "value": val,
                    "cumulative": d["cumulative"],
                    "price": d["close"],
                })

    signals.sort(key=lambda s: s["barsAgo"])
    return signals


async def run_waterfall_for_symbol(
    symbol: str,
    intervals: tuple[str, ...] = SUPPORTED_INTERVALS,
    market: str = "crypto",
    max_bars_ago: int = 10,
) -> List[dict]:
    """Fetch OHLCV across timeframes and return recent waterfall signals for one symbol."""
    mkt_param = "futures" if market == "stocks" else "spot"
    limits = [CANDLE_LIMIT] * len(intervals)
    candles_by_tf = await get_ohlcv_multi(symbol, list(intervals), limits, market=mkt_param)

    found: List[dict] = []
    for tf, candles in zip(intervals, candles_by_tf):
        if not candles or len(candles) < 15:
            continue
        series = compute_waterfall_series(candles)
        signals = detect_waterfall_signals(series)
        ltp = series[-1]["close"] if series else 0.0
        for sig in signals:
            if sig["barsAgo"] <= max_bars_ago:
                found.append({
                    "market": market,
                    "symbol": symbol,
                    "timeframe": tf,
                    "signalType": sig["type"],
                    "label": SIGNAL_LABELS.get(sig["type"], sig["type"]),
                    "barsAgo": sig["barsAgo"],
                    "candleTime": sig["candleTime"],
                    "date": sig["date"],
                    "value": round(sig["value"], 4),
                    "price": ltp,
                })
    return found
