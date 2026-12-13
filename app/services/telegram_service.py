"""
Telegram Notification Service
─────────────────────────────
Sends consolidation breakout signals to subscribed Telegram channels/groups.

Environment:
  TELEGRAM_BOT_TOKEN  — BotFather token
  TELEGRAM_CHAT_IDS   — comma-separated default chat IDs to broadcast to
"""

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")


def _bot_url(method: str) -> str:
    return f"{TELEGRAM_API}/bot{BOT_TOKEN}/{method}"


def _format_signal_message(signal: dict) -> str:
    """Format a consolidation breakout signal into a Telegram-friendly message."""
    is_buy = signal.get("signal") == "BUY"
    emoji = "🟢" if is_buy else "🔴"
    direction = "LONG" if is_buy else "SHORT"

    symbol = signal.get("symbol", "???")
    tf = signal.get("timeframe", "?")
    close = signal.get("close", 0)
    ema25 = signal.get("ema25", 0)
    consol = signal.get("consolCount", 0)
    pct = signal.get("pctFromEma", 0)

    msg = (
        f"{emoji} *Consolidation Breakout — {direction}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🪙 *Symbol:* `{symbol}`\n"
        f"⏱ *Timeframe:* {tf}\n"
        f"💰 *Close:* `{close}`\n"
        f"📊 *EMA25:* `{ema25}`\n"
        f"📐 *Δ EMA:* `{pct:+.3f}%`\n"
        f"🔢 *Consolidation candles:* {consol}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📈 [TradingView](https://www.tradingview.com/chart/?symbol=BINANCE:{symbol})"
        f" | 🔗 [Binance](https://www.binance.com/en/trade/{symbol.replace('USDT', '')}_USDT)\n"
    )
    return msg


async def send_telegram_message(
    chat_id: str,
    text: str,
    parse_mode: str = "Markdown",
) -> bool:
    """Send a message to a Telegram chat. Returns True on success."""
    if not BOT_TOKEN:
        logger.warning("TELEGRAM_BOT_TOKEN not set — skipping message")
        return False

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                _bot_url("sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": parse_mode,
                    "disable_web_page_preview": True,
                },
                timeout=10,
            )
            if resp.status_code == 200:
                return True
            logger.error("Telegram send failed [%s]: %s", resp.status_code, resp.text)
            return False
    except Exception as exc:
        logger.error("Telegram send exception: %s", exc)
        return False


async def broadcast_signal(signal: dict, chat_ids: Optional[list[str]] = None) -> int:
    """Broadcast a signal to all given chat IDs. Returns count of successful sends."""
    if chat_ids is None:
        raw = os.getenv("TELEGRAM_CHAT_IDS", "")
        chat_ids = [c.strip() for c in raw.split(",") if c.strip()]

    if not chat_ids:
        return 0

    msg = _format_signal_message(signal)
    success = 0
    for cid in chat_ids:
        ok = await send_telegram_message(cid, msg)
        if ok:
            success += 1
    return success


async def broadcast_signals_batch(signals: list[dict], chat_ids: Optional[list[str]] = None) -> int:
    """Broadcast multiple signals. Groups them into a single summary message if > 5."""
    if not signals:
        return 0

    if chat_ids is None:
        raw = os.getenv("TELEGRAM_CHAT_IDS", "")
        chat_ids = [c.strip() for c in raw.split(",") if c.strip()]

    if not chat_ids:
        return 0

    # If few signals, send individual messages
    if len(signals) <= 5:
        total = 0
        for sig in signals:
            total += await broadcast_signal(sig, chat_ids)
        return total

    # Many signals → send a summary
    buy_signals = [s for s in signals if s.get("signal") == "BUY"]
    sell_signals = [s for s in signals if s.get("signal") == "SELL"]

    lines = ["🚨 *Consolidation Breakout Scanner*\n"]
    lines.append(f"Found *{len(signals)}* signals ({len(buy_signals)} BUY, {len(sell_signals)} SELL)\n")

    if buy_signals:
        lines.append("🟢 *LONG Signals:*")
        for s in buy_signals[:10]:
            lines.append(f"  • `{s['symbol']}` ({s.get('timeframe')}) — {s.get('consolCount')} bars")

    if sell_signals:
        lines.append("\n🔴 *SHORT Signals:*")
        for s in sell_signals[:10]:
            lines.append(f"  • `{s['symbol']}` ({s.get('timeframe')}) — {s.get('consolCount')} bars")

    if len(signals) > 10:
        lines.append(f"\n_…and {len(signals) - 10} more_")

    msg = "\n".join(lines)
    success = 0
    for cid in chat_ids:
        ok = await send_telegram_message(cid, msg)
        if ok:
            success += 1
    return success


_WF_EMOJI = {
    "strong_green": "🟢",
    "blue_dot": "🔵",
    "strong_red": "🔴",
    "purple_dot": "🟣",
}

_WF_SIGNAL_ORDER = {
    "strong_green": 0,
    "blue_dot": 1,
    "strong_red": 2,
    "purple_dot": 3,
}

_WF_SHORT_LABEL = {
    "strong_green": "Strong Buy Zone",
    "blue_dot": "Buy Zone",
    "strong_red": "Strong Sell Zone",
    "purple_dot": "Sell Zone",
}

_WF_TF_ORDER = {"15m": 0, "1h": 1, "2h": 2, "4h": 3}


def _resolve_chat_ids(chat_ids: Optional[list[str]] = None) -> list[str]:
    if chat_ids:
        return [c.strip() for c in chat_ids if c and c.strip()]
    raw = os.getenv("TELEGRAM_CHAT_IDS") or os.getenv("TELEGRAM_CHAT_ID", "")
    return [c.strip() for c in raw.split(",") if c.strip()]


def _format_waterfall_grouped_messages(signals: list[dict], max_chars: int = 3800) -> list[str]:
    """Group waterfall signals by Market (Crypto / US Stocks) -> Timeframe -> Green/Red order."""
    ordered = sorted(
        signals,
        key=lambda s: (
            0 if s.get("market") != "stocks" else 1,
            _WF_TF_ORDER.get(s.get("timeframe", ""), 99),
            _WF_SIGNAL_ORDER.get(s.get("signalType", ""), 99),
            s.get("barsAgo", 0),
            -abs(float(s.get("value", 0) or 0)),
        ),
    )

    lines: list[str] = [f"📊 <u><b>Trend Signals &amp; Pullback ({len(ordered)})</b></u>"]

    for market_key, market_title in (("crypto", "🪙 CRYPTO"), ("stocks", "🇺🇸 US STOCKS")):
        mkt_sigs = [s for s in ordered if (s.get("market") or "crypto") == market_key]
        if not mkt_sigs:
            continue

        lines.extend(["", "──────────────", f"<u><b>{market_title} ({len(mkt_sigs)})</b></u>"])

        # Group by timeframe in order
        tfs = sorted(
            {s.get("timeframe", "?") for s in mkt_sigs},
            key=lambda t: _WF_TF_ORDER.get(t, 99),
        )
        for tf in tfs:
            tf_sigs = [s for s in mkt_sigs if s.get("timeframe") == tf]
            lines.extend(["", f"⏱ <u><b>{tf} Timeframe</b></u>"])

            # Group by signal type in Green -> Red order
            sig_types = sorted(
                {s.get("signalType", "") for s in tf_sigs},
                key=lambda st: _WF_SIGNAL_ORDER.get(st, 99),
            )
            for st in sig_types:
                st_sigs = [s for s in tf_sigs if s.get("signalType") == st]
                emoji = _WF_EMOJI.get(st, "📊")
                label = _WF_SHORT_LABEL.get(st, st)
                lines.extend(["", f"  {emoji} <u><b>{label}</b></u>"])
                for s in st_sigs:
                    sym = s.get("symbol", "???")
                    price = s.get("price", 0)
                    url = f"https://chartap.com/charts/trend/{sym}"
                    lines.append(
                        f"    • <b>{sym}</b> — LTP: <code>{price}</code> | <a href=\"{url}\">View Chart</a>"
                    )

    # Chunk safely below Telegram's 4096 char limit
    messages: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        add_len = len(line) + 1
        if current and current_len + add_len > max_chars:
            messages.append("\n".join(current))
            current = [line]
            current_len = add_len
        else:
            current.append(line)
            current_len += add_len
    if current:
        messages.append("\n".join(current))
    return messages


async def broadcast_waterfall_alerts(
    signals: list[dict],
    chat_ids: Optional[list[str]] = None,
) -> int:
    """Broadcast new waterfall trend signals neatly grouped by Market, Timeframe, and Green/Red."""
    if not signals:
        return 0

    targets = _resolve_chat_ids(chat_ids)
    if not targets:
        return 0

    messages = _format_waterfall_grouped_messages(signals)
    total = 0
    for msg in messages:
        for cid in targets:
            if await send_telegram_message(cid, msg, parse_mode="HTML"):
                total += 1
    return total


_BO_MARKET_ORDER = {"crypto": 0, "stocks": 1, "commodities": 2}
_BO_TF_ORDER = {"15m": 0, "1h": 1, "4h": 2, "8h": 3}


def _format_breakout_report_messages(signals: list[dict], max_chars: int = 3800) -> list[str]:
    """Group consolidation breakout signals by Market (Crypto / US Stocks / Commodities) -> Timeframe -> BUY/SELL."""
    ordered = sorted(
        signals,
        key=lambda s: (
            _BO_MARKET_ORDER.get(s.get("market", "crypto"), 99),
            _BO_TF_ORDER.get(s.get("timeframe", ""), 99),
            0 if s.get("signal") == "BUY" else 1,
            -(s.get("consolCount") or 0),
        ),
    )

    base_url = os.getenv("NEXT_PUBLIC_SITE_URL", "https://chartap.com").rstrip("/")
    lines: list[str] = [f"🚀 <u><b>Consolidation Breakout Report ({len(ordered)})</b></u>"]

    for market_key, market_title in (
        ("crypto", "🪙 CRYPTO"),
        ("stocks", "🇺🇸 US STOCKS"),
        ("commodities", "🛢 COMMODITIES"),
    ):
        mkt_sigs = [s for s in ordered if (s.get("market") or "crypto") == market_key]
        if not mkt_sigs:
            continue

        lines.extend(["", "──────────────", f"<u><b>{market_title} ({len(mkt_sigs)})</b></u>"])
        tfs = sorted(
            {s.get("timeframe", "?") for s in mkt_sigs},
            key=lambda t: _BO_TF_ORDER.get(t, 99),
        )
        for tf in tfs:
            tf_sigs = [s for s in mkt_sigs if s.get("timeframe") == tf]
            lines.extend(["", f"⏱ <u><b>{tf} Timeframe</b></u>"])

            for sig_type in ("BUY", "SELL"):
                st_sigs = [s for s in tf_sigs if s.get("signal") == sig_type]
                if not st_sigs:
                    continue
                emoji = "🟢" if sig_type == "BUY" else "🔴"
                label = "BUY Zone" if sig_type == "BUY" else "SELL Zone"
                lines.extend(["", f"  {emoji} <u><b>{label}</b></u>"])
                for s in st_sigs:
                    sym = s.get("symbol", "???")
                    close = s.get("close", 0)
                    consol = s.get("consolCount", 0)
                    chart_path = (
                        f"/charts/breakout/{sym}"
                        if market_key == "crypto"
                        else f"/stocks/breakout/{sym}"
                    )
                    lines.append(
                        f"    • <b>{sym}</b> — LTP: <code>{close}</code> | Consol: <code>{consol}</code> | <a href=\"{base_url}{chart_path}\">View Chart</a>"
                    )

    messages: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        add_len = len(line) + 1
        if current and current_len + add_len > max_chars:
            messages.append("\n".join(current))
            current = [line]
            current_len = add_len
        else:
            current.append(line)
            current_len += add_len
    if current:
        messages.append("\n".join(current))
    return messages


async def broadcast_breakout_report(
    signals: list[dict],
    chat_ids: Optional[list[str]] = None,
) -> int:
    """Broadcast consolidation breakout signals grouped by Market, Timeframe, and BUY/SELL."""
    if not signals:
        return 0

    targets = _resolve_chat_ids(chat_ids)
    if not targets:
        return 0

    messages = _format_breakout_report_messages(signals)
    total = 0
    for msg in messages:
        for cid in targets:
            if await send_telegram_message(cid, msg, parse_mode="HTML"):
                total += 1
    return total
