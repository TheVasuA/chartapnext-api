"""
Touch Profile Bell S/R v3 + HTF EMA + Daily Levels Strategy.
─────────────────────────────────────────────────────────────────────────────
Ports the Pine Script indicator:
  "Chartap Touch Profile Bell S/R v3 + HTF EMA + Yesterday H/L + 2D Avg Pivot + Today H/L"

Scans 7 timeframes per symbol: 15m, 1h, 2h, 4h, 8h, 1d, 1w.
Uses Daily (1d) candles once per symbol for:
  • HTF EMA 20 / 50 / 200 & directional bias (BULLISH / BEARISH / NEUTRAL)
  • EMA confluence check (S/R within 0.25% of an HTF EMA)
  • Yesterday High / Low, Today developing High / Low, 2-Day Average Pivot
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

from app.services.indicators import build_dataframe, safe_float
from app.services.market_data import get_ohlcv_multi

logger = logging.getLogger(__name__)

SUPPORTED_INTERVALS: tuple[str, ...] = ("15m", "1h", "2h", "4h", "8h", "1d", "1w")

# Default Pine Script parameters
LOOKBACK = 500
BINS = 60
SMOOTH_R = 2
SR_THRESH = 0.50
MAX_SR = 6
MERGE_PCT = 0.30
CONF_PCT = 0.25
EMA_FAST = 20
EMA_MID = 50
EMA_SLOW = 200
RECENT_TOUCH_WINDOW = 150


def _clamp(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, val))


def _compute_ema_stack(closes: pd.Series, timeframe: str) -> Optional[dict]:
    """Compute EMA(20/50/200) stack and BULLISH/BEARISH/NEUTRAL bias."""
    if closes is None or len(closes) < 30:
        return None
    ema_f_s = closes.ewm(span=EMA_FAST, adjust=False).mean()
    ema_m_s = closes.ewm(span=EMA_MID, adjust=False).mean()
    ema_s_s = closes.ewm(span=EMA_SLOW, adjust=False).mean()

    h_f = safe_float(ema_f_s.iloc[-1])
    h_m = safe_float(ema_m_s.iloc[-1])
    h_s = safe_float(ema_s_s.iloc[-1])
    h_close = safe_float(closes.iloc[-1])

    if h_f is None or h_m is None or h_s is None or h_close is None:
        return None

    bull_stack = h_f > h_m and h_m > h_s
    bear_stack = h_f < h_m and h_m < h_s
    if bull_stack and h_close > h_f:
        bias = "BULLISH"
    elif bear_stack and h_close < h_f:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    stack = "Bull" if bull_stack else ("Bear" if bear_stack else "Mixed")
    return {
        "timeframe": timeframe,
        "ema_fast": round(h_f, 8),
        "ema_mid": round(h_m, 8),
        "ema_slow": round(h_s, 8),
        "htf_close": round(h_close, 8),
        "close_vs_fast": "Above" if h_close > h_f else "Below",
        "stack": stack,
        "bias": bias,
    }


def compute_htf_context(candles_1d: list[dict]) -> Optional[dict]:
    """Compute Daily (1d) HTF EMAs, bias, and Yesterday/Today/2D-Pivot levels."""
    if not candles_1d or len(candles_1d) < 30:
        return None

    df = build_dataframe(candles_1d)
    if len(df) < 30:
        return None

    ema_ctx = _compute_ema_stack(df["close"], "1d")
    if not ema_ctx:
        return None

    # Daily levels: [-1] = today developing, [-2] = yesterday, [-3] = day before yesterday
    td_h = safe_float(df["high"].iloc[-1])
    td_l = safe_float(df["low"].iloc[-1])

    pd_h = safe_float(df["high"].iloc[-2]) if len(df) >= 2 else None
    pd_l = safe_float(df["low"].iloc[-2]) if len(df) >= 2 else None
    pd_c = safe_float(df["close"].iloc[-2]) if len(df) >= 2 else None

    avg_pivot_2d = None
    if len(df) >= 3 and pd_h is not None and pd_l is not None and pd_c is not None:
        p_h2 = safe_float(df["high"].iloc[-3])
        p_l2 = safe_float(df["low"].iloc[-3])
        p_c2 = safe_float(df["close"].iloc[-3])
        if p_h2 is not None and p_l2 is not None and p_c2 is not None:
            pv_yest = (pd_h + pd_l + pd_c) / 3.0
            pv_day_bef = (p_h2 + p_l2 + p_c2) / 3.0
            avg_pivot_2d = (pv_yest + pv_day_bef) / 2.0

    return {
        **ema_ctx,
        "yesterday_high": round(pd_h, 8) if pd_h is not None else None,
        "yesterday_low": round(pd_l, 8) if pd_l is not None else None,
        "today_high": round(td_h, 8) if td_h is not None else None,
        "today_low": round(td_l, 8) if td_l is not None else None,
        "avg_pivot_2d": round(avg_pivot_2d, 8) if avg_pivot_2d is not None else None,
    }


def compute_touch_profile(
    symbol: str,
    interval: str,
    candles: list[dict],
    htf_ctx: Optional[dict],
    touch_mode: str = "Visit",
    vol_weight: bool = False,
    market: str = "crypto",
) -> Optional[dict]:
    """Compute Touch Profile Bell S/R + touch points for one (symbol, interval)."""
    if not candles or len(candles) < 10:
        return None

    bars = candles[-LOOKBACK:]
    n = len(bars)

    highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
    lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)
    opens = np.array([float(b["open"]) for b in bars], dtype=np.float64)
    closes = np.array([float(b["close"]) for b in bars], dtype=np.float64)
    vols = np.array([float(b.get("volume") or 0.0) for b in bars], dtype=np.float64)
    times = [int(b["open_time"]) for b in bars]

    hi = float(np.max(highs))
    lo = float(np.min(lows))
    step = (hi - lo) / BINS
    if step <= 0:
        return None

    last_close = float(closes[-1])
    last_high = float(highs[-1])
    last_low = float(lows[-1])
    prev_high = float(highs[-2]) if n >= 2 else last_high
    prev_low = float(lows[-2]) if n >= 2 else last_low

    # 1) Touch counts per bin
    counts = np.zeros(BINS, dtype=np.float64)
    for i in range(n):
        h = highs[i]
        l = lows[i]
        b_h = max(opens[i], closes[i])
        b_l = min(opens[i], closes[i])
        wt = vols[i] if vol_weight else 1.0

        k_lo = _clamp(int(np.floor((l - lo) / step)), 0, BINS - 1)
        k_hi = _clamp(int(np.floor((h - lo) / step)), 0, BINS - 1)
        kb_lo = _clamp(int(np.floor((b_l - lo) / step)), 0, BINS - 1)
        kb_hi = _clamp(int(np.floor((b_h - lo) / step)), 0, BINS - 1)

        for k in range(k_lo, k_hi + 1):
            if touch_mode == "Visit" or k < kb_lo or k > kb_hi:
                counts[k] += wt

    # 2) Bell-shaped smoothing (triangular kernel)
    sm = np.zeros(BINS, dtype=np.float64)
    for k in range(BINS):
        j_start = max(0, k - SMOOTH_R)
        j_end = min(BINS - 1, k + SMOOTH_R)
        sum_w = 0.0
        sum_v = 0.0
        for j in range(j_start, j_end + 1):
            w = float(SMOOTH_R + 1 - abs(j - k))
            sum_v += w * counts[j]
            sum_w += w
        sm[k] = sum_v / sum_w if sum_w > 0 else 0.0

    max_sm = float(np.max(sm))
    if max_sm <= 0:
        max_sm = 1.0

    # 3) Profile bins (compact representation for UI histogram)
    profile_bins = []
    for k in range(BINS):
        v = float(sm[k])
        ratio = v / max_sm
        if ratio > 0.01:
            profile_bins.append({
                "bin": k,
                "lo": round(lo + k * step, 8),
                "hi": round(lo + (k + 1) * step, 8),
                "ratio": round(ratio, 4),
                "touches": int(round(counts[k])),
            })

    # 4) POC (Point of Control)
    poc_idx = int(np.argmax(sm))
    poc_price = lo + (poc_idx + 0.5) * step
    poc_touches = int(round(counts[poc_idx]))

    # 5) S/R candidates: local peaks above threshold
    candidates: list[tuple[int, float]] = []
    for k in range(BINS):
        v = float(sm[k])
        prev_v = 0.0 if k == 0 else float(sm[k - 1])
        next_v = 0.0 if k == BINS - 1 else float(sm[k + 1])
        if v >= SR_THRESH * max_sm and v >= prev_v and v > next_v:
            candidates.append((k, v))

    # Sort strongest first
    candidates.sort(key=lambda x: x[1], reverse=True)

    # 6) Merge nearby levels, compute EMA confluence & touch points
    merge_abs = (MERGE_PCT / 100.0) * last_close
    conf_tol = (CONF_PCT / 100.0) * last_close
    h_f = htf_ctx["ema_fast"] if htf_ctx else None
    h_m = htf_ctx["ema_mid"] if htf_ctx else None
    h_s = htf_ctx["ema_slow"] if htf_ctx else None

    accepted_prices: list[float] = []
    sr_levels: list[dict] = []
    ema_confluent_count = 0
    recent_start = max(0, n - RECENT_TOUCH_WINDOW)

    for idx, sm_val in candidates:
        if len(sr_levels) >= MAX_SR:
            break
        lvl = lo + (idx + 0.5) * step
        if any(abs(a - lvl) < merge_abs for a in accepted_prices):
            continue

        accepted_prices.append(lvl)
        strength = float(sm_val / max_sm)
        is_res = lvl > last_close
        lvl_type = "R" if is_res else "S"
        tc = int(round(counts[idx]))

        ema_hit = False
        if h_f is not None and h_m is not None and h_s is not None:
            ema_hit = (
                abs(lvl - h_f) <= conf_tol
                or abs(lvl - h_m) <= conf_tol
                or abs(lvl - h_s) <= conf_tol
            )
        if ema_hit:
            ema_confluent_count += 1

        # Touch points on recent candles (open_time ms) for chart dot markers
        half_step = step / 2.0
        touch_times = [
            times[i]
            for i in range(recent_start, n)
            if lows[i] <= lvl + half_step and highs[i] >= lvl - half_step
        ]

        touching_last = (last_low <= lvl + half_step and last_high >= lvl - half_step)
        touching_prev = (prev_low <= lvl + half_step and prev_high >= lvl - half_step)
        touching_now = touching_last or touching_prev
        dist_pct = ((lvl - last_close) / last_close) * 100.0 if last_close > 0 else 0.0

        sr_levels.append({
            "price": round(lvl, 8),
            "type": lvl_type,
            "strength": round(strength, 4),
            "strength_pct": int(round(strength * 100)),
            "touches": tc,
            "ema_confluence": ema_hit,
            "dist_pct": round(dist_pct, 3),
            "touching_now": touching_now,
            "touch_times": touch_times[-40:],  # cap per level to keep Redis compact
        })

    # Determine nearest support / resistance and overall touch signal
    supports = [lv for lv in sr_levels if lv["type"] == "S"]
    resistances = [lv for lv in sr_levels if lv["type"] == "R"]
    supports.sort(key=lambda x: abs(x["dist_pct"]))
    resistances.sort(key=lambda x: abs(x["dist_pct"]))

    nearest_s = supports[0] if supports else None
    nearest_r = resistances[0] if resistances else None

    touching_levels = [lv for lv in sr_levels if lv["touching_now"]]
    touching_levels.sort(key=lambda x: x["strength"], reverse=True)

    signal = "WAIT"
    active_level = None
    if touching_levels:
        active_level = touching_levels[0]
        signal = "RESISTANCE_TOUCH" if active_level["type"] == "R" else "SUPPORT_TOUCH"
    else:
        # Check proximity within 0.75%
        closest = min(sr_levels, key=lambda x: abs(x["dist_pct"]), default=None)
        if closest and abs(closest["dist_pct"]) <= 0.75:
            active_level = closest
            signal = "NEAR_RESISTANCE" if closest["type"] == "R" else "NEAR_SUPPORT"

    tf_ema = _compute_ema_stack(pd.Series(closes), interval)

    return {
        "symbol": symbol,
        "market": market,
        "interval": interval,
        "price": round(last_close, 8),
        "signal": signal,
        "active_level": active_level,
        "nearest_support": nearest_s,
        "nearest_resistance": nearest_r,
        "sr_levels": sr_levels,
        "poc": {
            "price": round(poc_price, 8),
            "touches": poc_touches,
        },
        "profile_bins": profile_bins,
        "bin_step": round(step, 8),
        "range_hi": round(hi, 8),
        "range_lo": round(lo, 8),
        "bars_analyzed": n,
        "ema_confluent_count": ema_confluent_count,
        "tf_ema": tf_ema,
        "htf": htf_ctx,
        "params": {
            "lookback": LOOKBACK,
            "bins": BINS,
            "smooth_r": SMOOTH_R,
            "sr_thresh": SR_THRESH,
            "max_sr": MAX_SR,
            "merge_pct": MERGE_PCT,
            "conf_pct": CONF_PCT,
            "touch_mode": touch_mode,
            "vol_weight": vol_weight,
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


async def run_touch_profile_for_symbol(
    symbol: str,
    intervals: tuple[str, ...] = SUPPORTED_INTERVALS,
    market: str = "crypto",
) -> dict[str, dict]:
    """Fetch candles for all requested timeframes + 1d HTF once, and compute profiles."""
    # Ensure 1d is fetched once (even if not in intervals) for HTF EMA + daily levels
    fetch_list = list(dict.fromkeys([*intervals, "1d"]))
    limits = [LOOKBACK for _ in fetch_list]
    feed_market = "futures" if market == "stocks" else "spot"

    all_candles = await get_ohlcv_multi(symbol, fetch_list, limits, market=feed_market)
    by_tf = dict(zip(fetch_list, all_candles))

    htf_ctx = compute_htf_context(by_tf.get("1d", []))
    results: dict[str, dict] = {}
    for iv in intervals:
        res = compute_touch_profile(symbol, iv, by_tf.get(iv, []), htf_ctx, market=market)
        if res:
            results[iv] = res
    return results


async def run_touch_profile_single(
    symbol: str,
    interval: str,
    market: str = "crypto",
) -> Optional[dict]:
    """Compute Touch Profile for a single (symbol, interval, market) on demand."""
    if interval not in SUPPORTED_INTERVALS:
        interval = "1h"
    res = await run_touch_profile_for_symbol(symbol, intervals=(interval,), market=market)
    return res.get(interval)
