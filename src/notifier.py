from __future__ import annotations

import html
import logging
from datetime import timedelta, timezone
from typing import Any

import requests

from .charts import render_signal_chart
from .models import TradeSignal

logger = logging.getLogger(__name__)
TELEGRAM_API_BASE = "https://api.telegram.org"


def format_signal_message(
    signal: TradeSignal,
    secondary_tz_label: str = "EAT",
    secondary_tz_offset_hours: int = 3,
    account_cfg: dict[str, Any] | None = None,
) -> str:
    """Format a clean HTML Telegram alert message for a TradeSignal."""
    is_sell = signal.direction == "bearish"
    header_emoji = "🔴" if is_sell else "🟢"
    action = "SELL" if is_sell else "BUY"
    d = signal.decimals

    ts_utc = signal.d_timestamp.astimezone(timezone.utc)
    ts_utc_str = ts_utc.strftime("%Y-%m-%d %H:%M UTC")
    if secondary_tz_label and secondary_tz_offset_hours:
        ts_sec = ts_utc + timedelta(hours=secondary_tz_offset_hours)
        time_line = f"{ts_utc_str}  ({ts_sec.strftime('%H:%M')} {html.escape(secondary_tz_label)})"
    else:
        time_line = ts_utc_str

    lines = [
        f"{header_emoji} <b>{action} SIGNAL — {html.escape(signal.display_name)}</b>",
        "",
        f"<b>Pattern (Point D):</b> {html.escape(signal.pattern_name)}",
        f"<b>Timeframe:</b> {signal.entry_tf.upper()} entry  |  {signal.structure_tf.upper()} ABCD structure",
        f"<b>Session:</b> {html.escape(signal.session)}",
    ]
    if signal.htf_ema_period is not None and signal.htf_ema_value is not None:
        trend_word = "Bearish (below)" if is_sell else "Bullish (above)"
        lines.append(
            f"<b>1h Trend:</b> {trend_word} EMA{signal.htf_ema_period} (<code>{signal.htf_ema_value:.{d}f}</code>)"
        )

    lines.extend([
        "",
        f"<b>Entry:</b> <code>{signal.entry:.{d}f}</code> (new candle open)",
        f"<b>Stop Loss:</b> <code>{signal.stop_loss:.{d}f}</code> (last candle {'high' if is_sell else 'low'})",
    ])
    if signal.partial_tp is not None and signal.partial_tp_rr is not None:
        be_note = " → move SL to Entry (BE)" if signal.move_sl_to_be else ""
        lines.append(
            f"<b>TP1 ({signal.partial_tp_pct}% @ 1:{signal.partial_tp_rr:g}):</b> <code>{signal.partial_tp:.{d}f}</code>{be_note}"
        )
        lines.append(
            f"<b>TP2 (Final @ 1:{signal.risk_reward:g}):</b> <code>{signal.take_profit:.{d}f}</code>"
        )
    else:
        lines.append(
            f"<b>Take Profit (1:{signal.risk_reward:g}):</b> <code>{signal.take_profit:.{d}f}</code>"
        )

    lines.append(
        f"<b>Risk:</b> <code>{signal.risk:.{d}f}</code> ({signal.risk_pct:.3f}%)  →  <b>Max Reward:</b> <code>{signal.reward:.{d}f}</code>"
    )

    # $50 starting account position sizing helper
    acc = account_cfg or {}
    bal = float(acc.get("starting_balance_usd", 0.0) or 0.0)
    def_risk_pct = float(acc.get("default_risk_pct", 2.0) or 2.0)
    if bal > 0 and signal.risk > 0:
        risk_usd = bal * (def_risk_pct / 100.0)
        qty = risk_usd / signal.risk
        qty_str = f"{qty:.5f}" if qty < 0.1 else f"{qty:.4f}" if qty < 1 else f"{qty:.3f}"
        lines.append("")
        lines.append(
            f"<b>Sizing (${bal:g} acct):</b> {def_risk_pct:g}% = <b>${risk_usd:.2f}</b> risk (qty ≈ <code>{qty_str}</code>)"
        )
        lines.append(
            f"<i>Other risk: 1%=${bal*0.01:.2f} | 2%=${bal*0.02:.2f} | 5%=${bal*0.05:.2f} | 10%=${bal*0.10:.2f}</i>"
        )

    lines.extend([
        "",
        f"<b>ABCD Map:</b> A <code>{signal.structure.a_level:.{d}f}</code>  |  B <code>{signal.structure.b.price:.{d}f}</code>  |  C <code>{signal.structure.c.price:.{d}f}</code>",
        f"<b>Candle Time:</b> {time_line}",
        f"<b>Data Feed:</b> {html.escape(signal.data_source)}",
    ])
    return "\n".join(lines)


def send_telegram_signal(
    bot_token: str,
    chat_id: str,
    signal: TradeSignal,
    send_chart: bool = True,
    notif_cfg: dict[str, Any] | None = None,
    account_cfg: dict[str, Any] | None = None,
) -> bool:
    """Send a trading signal to Telegram via Bot API (photo + caption, or text fallback)."""
    if not bot_token or not chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required.")

    cfg = notif_cfg or {}
    caption = format_signal_message(
        signal,
        secondary_tz_label=str(cfg.get("secondary_tz_label", "EAT")),
        secondary_tz_offset_hours=int(cfg.get("secondary_tz_offset_hours", 3)),
        account_cfg=account_cfg,
    )

    if send_chart and signal.candles_for_chart:
        try:
            png_bytes = render_signal_chart(signal)
            url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendPhoto"
            resp = requests.post(
                url,
                data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
                files={"photo": (f"{signal.symbol}_{signal.entry_tf}.png", png_bytes, "image/png")},
                timeout=20,
            )
            if resp.ok and resp.json().get("ok"):
                return True
            logger.warning("sendPhoto failed (%s): %s — falling back to sendMessage", resp.status_code, resp.text)
        except Exception as exc:
            logger.warning("Chart render/send failed (%s) — falling back to sendMessage", exc)

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": caption, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=15,
    )
    resp.raise_for_status()
    return bool(resp.json().get("ok"))


def send_telegram_text(bot_token: str, chat_id: str, text: str) -> bool:
    if not bot_token or not chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required.")
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=15,
    )
    resp.raise_for_status()
    return bool(resp.json().get("ok"))
