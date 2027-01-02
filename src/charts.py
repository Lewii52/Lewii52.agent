from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from .models import Candle, TradeSignal


def _find_nearest_idx(candles: Sequence[Candle], target_ts: datetime) -> int | None:
    if not candles:
        return None
    target_epoch = target_ts.astimezone(timezone.utc).timestamp()
    best_idx = min(
        range(len(candles)),
        key=lambda i: abs(candles[i].timestamp.astimezone(timezone.utc).timestamp() - target_epoch),
    )
    return best_idx


def render_signal_chart(signal: TradeSignal, output_path: str | Path | None = None) -> bytes:
    """
    Render a TradingView-style light candlestick chart matching the user's screenshots:
      - Navy blue bullish candles, orange bearish candles
      - Blue horizontal line at key level A
      - Labels for A, B, C, D (when within the chart window)
      - Entry, Stop Loss, and 1:5 Take Profit lines + shaded RR position box
    Returns PNG bytes (and optionally writes to `output_path`).
    """
    candles = list(signal.candles_for_chart)
    if not candles:
        raise ValueError("Signal contains no chart candles")

    bull_color = "#0b1e78"  # Deep navy (matches user's screenshots)
    bear_color = "#f57c1f"  # Orange (matches user's screenshots)
    a_line_color = "#1f6feb"
    sl_color = "#d93025"
    tp_color = "#0f9d58"
    entry_color = "#374151"

    fig, ax = plt.subplots(figsize=(10.5, 6.0), dpi=140)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#ffffff")

    n = len(candles)
    candle_width = 0.62

    for i, c in enumerate(candles):
        color = bull_color if c.close >= c.open else bear_color
        # Wick
        ax.plot([i, i], [c.low, c.high], color=color, linewidth=1.0, zorder=2)
        # Body
        body_bottom = min(c.open, c.close)
        body_height = max(abs(c.close - c.open), (c.high - c.low) * 0.02 + 1e-9)
        rect = Rectangle(
            (i - candle_width / 2, body_bottom),
            candle_width,
            body_height,
            facecolor=color,
            edgecolor=color,
            linewidth=0.8,
            zorder=3,
        )
        ax.add_patch(rect)

    # Highlight confirmation pattern candles at D
    if signal.pattern_indices:
        p_start = min(signal.pattern_indices)
        p_end = max(signal.pattern_indices)
        p_low = min(candles[i].low for i in signal.pattern_indices if 0 <= i < n)
        p_high = max(candles[i].high for i in signal.pattern_indices if 0 <= i < n)
        pad_y = max((p_high - p_low) * 0.15, signal.risk * 0.2)
        highlight = Rectangle(
            (p_start - 0.55, p_low - pad_y),
            (p_end - p_start) + 1.1,
            (p_high - p_low) + 2 * pad_y,
            facecolor="#fef08a",
            edgecolor="#eab308",
            alpha=0.22,
            linewidth=1.2,
            linestyle="--",
            zorder=1,
        )
        ax.add_patch(highlight)

    # Horizontal blue line at level A (badge pinned on LEFT side so it never collides with Entry/SL/TP)
    a_level = signal.structure.a_level
    right_pad = 16
    ax.axhline(a_level, color=a_line_color, linewidth=1.5, linestyle="-", zorder=1)
    ax.text(
        -0.4,
        a_level,
        f" A {a_level:.{signal.decimals}f} ",
        color="#ffffff",
        fontsize=8,
        fontweight="bold",
        va="center",
        ha="left",
        bbox=dict(boxstyle="round,pad=0.22", facecolor=a_line_color, edgecolor="none"),
        zorder=6,
    )

    # Annotate A, B, C, D points when their timestamps lie inside the chart window
    first_ts = candles[0].timestamp.astimezone(timezone.utc).timestamp()
    for lbl, piv in [
        ("A", signal.structure.a),
        ("B", signal.structure.b),
        ("C", signal.structure.c),
    ]:
        if piv.timestamp.astimezone(timezone.utc).timestamp() >= first_ts - 900:
            p_idx = _find_nearest_idx(candles, piv.timestamp)
            if p_idx is not None:
                is_high = piv.kind == "high"
                y_val = piv.price
                offset = 14 if is_high else -16
                ax.annotate(
                    lbl,
                    xy=(p_idx, y_val),
                    xytext=(0, offset),
                    textcoords="offset points",
                    ha="center",
                    va="center",
                    fontsize=11,
                    fontweight="bold",
                    color="#111827",
                    zorder=6,
                )

    # Always label D at the last confirmation candle
    d_idx = n - 1
    d_y = signal.d_high if signal.direction == "bearish" else signal.d_low
    d_offset = 18 if signal.direction == "bearish" else -18
    ax.annotate(
        "D",
        xy=(d_idx, d_y),
        xytext=(0, d_offset),
        textcoords="offset points",
        ha="center",
        va="center",
        fontsize=12,
        fontweight="bold",
        color="#111827",
        zorder=6,
    )

    # Shaded Risk & Reward (1:5) projection box from Entry candle forward
    box_x = d_idx + 0.35
    box_w = 7.5
    sl_bottom = min(signal.entry, signal.stop_loss)
    sl_h = abs(signal.stop_loss - signal.entry)
    tp_bottom = min(signal.entry, signal.take_profit)
    tp_h = abs(signal.take_profit - signal.entry)

    ax.add_patch(
        Rectangle((box_x, sl_bottom), box_w, sl_h, facecolor=sl_color, alpha=0.18, edgecolor=sl_color, linewidth=0.9, zorder=2)
    )
    ax.add_patch(
        Rectangle((box_x, tp_bottom), box_w, tp_h, facecolor=tp_color, alpha=0.16, edgecolor=tp_color, linewidth=0.9, zorder=2)
    )

    # Smart Y limits covering candles, A line, SL, and TP cleanly
    ys = [c.low for c in candles] + [c.high for c in candles] + [a_level, signal.stop_loss, signal.take_profit]
    y_min, y_max = min(ys), max(ys)
    y_pad = max((y_max - y_min) * 0.11, signal.risk * 0.6)
    ax.set_ylim(y_min - y_pad, y_max + y_pad)
    ax.set_xlim(-1, n + right_pad + 3.0)

    # De-overlap Entry / SL / TP1 / TP2 text labels while keeping dashed rays at exact prices
    full_span = (y_max + y_pad) - (y_min - y_pad)
    min_gap = full_span * 0.045
    partial_color = "#0284c7"
    label_items = [
        (signal.stop_loss, sl_color, f"SL {signal.stop_loss:.{signal.decimals}f}"),
        (signal.entry, entry_color, f"ENTRY {signal.entry:.{signal.decimals}f}"),
    ]
    if signal.partial_tp is not None and signal.partial_tp_rr is not None:
        be_tag = "+BE" if signal.move_sl_to_be else ""
        label_items.append(
            (
                signal.partial_tp,
                partial_color,
                f"TP1 ({signal.partial_tp_pct}% 1:{signal.partial_tp_rr:g}{be_tag}) {signal.partial_tp:.{signal.decimals}f}",
            )
        )
        tp_label = f"TP2 1:{signal.risk_reward:g} {signal.take_profit:.{signal.decimals}f}"
    else:
        tp_label = f"TP 1:{signal.risk_reward:g} {signal.take_profit:.{signal.decimals}f}"
    label_items.append((signal.take_profit, tp_color, tp_label))

    raw_labels = sorted(label_items, key=lambda item: item[0])
    placed_y: list[float] = []
    for y_price, color, tag in raw_labels:
        ax.plot([box_x, box_x + box_w], [y_price, y_price], color=color, linewidth=1.2, linestyle="--", zorder=4)
        label_y = y_price
        if placed_y and (label_y - placed_y[-1]) < min_gap:
            label_y = placed_y[-1] + min_gap
        placed_y.append(label_y)
        ax.annotate(
            tag,
            xy=(box_x + box_w, y_price),
            xytext=(box_x + box_w + 0.55, label_y),
            color=color,
            fontsize=7.3,
            fontweight="bold",
            va="center",
            ha="left",
            arrowprops=dict(arrowstyle="-", color=color, lw=0.7, alpha=0.6) if abs(label_y - y_price) > full_span * 0.008 else None,
            bbox=dict(boxstyle="round,pad=0.16", facecolor="#ffffff", edgecolor="none", alpha=0.88),
            zorder=5,
        )

    # X axis ticks (UTC HH:MM)
    step = max(1, n // 7)
    tick_idxs = list(range(0, n, step))
    if (n - 1) not in tick_idxs:
        tick_idxs.append(n - 1)
    ax.set_xticks(tick_idxs)
    ax.set_xticklabels(
        [candles[i].timestamp.astimezone(timezone.utc).strftime("%H:%M") for i in tick_idxs],
        fontsize=8,
        color="#4b5563",
    )
    ax.yaxis.tick_right()
    ax.tick_params(axis="y", labelsize=8, colors="#4b5563")
    ax.grid(color="#e5e7eb", linewidth=0.6, alpha=0.8)

    dir_tag = "SELL (BEARISH)" if signal.direction == "bearish" else "BUY (BULLISH)"
    dir_prefix = "▼" if signal.direction == "bearish" else "▲"
    ax.set_title(
        f"{dir_prefix} {signal.display_name}  •  {signal.entry_tf.upper()} Entry ({signal.structure_tf.upper()} ABCD)  •  {dir_tag}  •  {signal.pattern_name}",
        fontsize=11,
        fontweight="bold",
        color="#111827",
        loc="left",
        pad=12,
    )
    ax.text(
        0.01,
        0.02,
        f"Session: {signal.session}  |  RR 1:{signal.risk_reward:g}  |  Source: {signal.data_source}",
        transform=ax.transAxes,
        fontsize=7.5,
        color="#6b7280",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="#f9fafb", edgecolor="#e5e7eb", alpha=0.9),
    )

    for spine in ("top", "left"):
        ax.spines[spine].set_visible(False)
    for spine in ("bottom", "right"):
        ax.spines[spine].set_color("#d1d5db")

    plt.tight_layout(rect=(0.01, 0.0, 0.98, 0.98))

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    png_bytes = buf.getvalue()

    if output_path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png_bytes)

    return png_bytes
