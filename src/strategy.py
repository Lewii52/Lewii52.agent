from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from .models import Candle, Direction, Pivot, StructureABCD, TradeSignal
from .patterns import compute_atr, detect_patterns_at


def classify_session(ts: datetime) -> str:
    """Return informational trading session label."""
    u = ts.astimezone(timezone.utc)
    if u.weekday() == 5 or (u.weekday() == 6 and u.hour < 21) or (u.weekday() == 4 and u.hour >= 22):
        return "Weekend / 24/7 Crypto"
    h = u.hour
    if 12 <= h < 16:
        return "London / New York Overlap"
    if 7 <= h < 12:
        return "London"
    if 16 <= h < 21:
        return "New York"
    return "Asia"


def is_session_allowed(ts: datetime, sessions_cfg: dict[str, Any] | None = None) -> bool:
    """Return True if the timestamp falls in an enabled session (mode='all' allows everything)."""
    cfg = sessions_cfg or {}
    if str(cfg.get("mode", "all")).lower() == "all":
        return True
    allowed = set(cfg.get("allowed", []))
    if not allowed:
        return True
    return classify_session(ts) in allowed


def compute_ema(candles: Sequence[Candle], period: int) -> float | None:
    """Compute the latest Exponential Moving Average of candle closes."""
    if not candles or period <= 0 or len(candles) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    ema = candles[0].close
    for c in candles[1:]:
        ema = alpha * c.close + (1.0 - alpha) * ema
    return ema


def find_pivots(
    candles: Sequence[Candle],
    left: int = 3,
    right: int = 2,
) -> list[Pivot]:
    """Identify confirmed fractal swing highs and lows without look-ahead bias."""
    pivots: list[Pivot] = []
    n = len(candles)
    if n < left + right + 1:
        return pivots
    for i in range(left, n - right):
        c = candles[i]
        window = candles[i - left : i + right + 1]
        if all(c.high >= w.high for j, w in enumerate(window) if j != left) and any(
            c.high > w.high for j, w in enumerate(window) if j != left
        ):
            pivots.append(Pivot(index=i, timestamp=c.timestamp, price=c.high, kind="high"))
        if all(c.low <= w.low for j, w in enumerate(window) if j != left) and any(
            c.low < w.low for j, w in enumerate(window) if j != left
        ):
            pivots.append(Pivot(index=i, timestamp=c.timestamp, price=c.low, kind="low"))
    pivots.sort(key=lambda p: (p.index, 0 if p.kind == "low" else 1))
    return pivots


def detect_abcd_structures(
    symbol: str,
    structure_candles: Sequence[Candle],
    structure_tf: str,
    strategy_cfg: dict[str, Any] | None = None,
    max_per_direction: int = 3,
) -> list[StructureABCD]:
    """
    Detect active A -> B -> C Break & Retest structures on `structure_candles`.

    Bearish (exact screenshot layout):
      A = swing low (key level)
      B = swing high above A
      C = break below A (BOS), new lower low
      D = price later pulls back up to retest A (checked on entry TF)

    Bullish (mirror image):
      A = swing high (key level)
      B = swing low below A
      C = break above A (BOS), new higher high
      D = price later pulls back down to retest A (checked on entry TF)
    """
    cfg = strategy_cfg or {}
    left = int(cfg.get("pivot_left", 3))
    right = int(cfg.get("pivot_right", 2))
    lookback = int(cfg.get("structure_lookback_bars", 180))
    min_ab_atr = float(cfg.get("min_ab_atr_mult", 0.8))
    min_bos_atr = float(cfg.get("min_bos_atr_mult", 0.1))
    require_bos_close = bool(cfg.get("require_bos_close", True))
    max_pierce_atr = float(cfg.get("max_pierce_atr_mult", 1.0))

    if len(structure_candles) < left + right + 10:
        return []

    scoped = list(structure_candles[-lookback:])
    atr = compute_atr(scoped, period=14)
    if atr <= 0:
        return []

    pivots = find_pivots(scoped, left=left, right=right)
    if len(pivots) < 2:
        return []

    min_ab = min_ab_atr * atr
    min_bos = min_bos_atr * atr
    invalid_pierce = max(max_pierce_atr * atr * 1.5, scoped[-1].close * 0.002)

    results: list[StructureABCD] = []

    for direction in ("bearish", "bullish"):
        found: list[StructureABCD] = []
        seen_a_levels: set[float] = set()
        # Iterate newest B pivots first to prioritize the freshest valid A-B-C setups
        b_kind = "high" if direction == "bearish" else "low"
        a_kind = "low" if direction == "bearish" else "high"

        b_pivots = [p for p in reversed(pivots) if p.kind == b_kind]
        for b in b_pivots:
            if len(found) >= max_per_direction:
                break
            # Find the closest preceding A pivot before B
            a_candidates = [p for p in reversed(pivots) if p.kind == a_kind and p.index < b.index]
            if not a_candidates:
                continue

            for a in a_candidates[:3]:
                if direction == "bearish":
                    if (b.price - a.price) < min_ab:
                        continue
                    # Locate C: lowest candle strictly after B that breaks below A
                    post_b = scoped[b.index + 1 :]
                    if len(post_b) < 2:
                        continue
                    c_rel = min(range(len(post_b)), key=lambda idx: post_b[idx].low)
                    c_idx = b.index + 1 + c_rel
                    c_candle = scoped[c_idx]
                    if c_candle.low >= a.price - min_bos:
                        continue
                    if require_bos_close:
                        if not any(bar.close < a.price for bar in scoped[b.index + 1 : c_idx + 1]):
                            continue
                    # Reject if any candle after C closed decisively above B or far above A
                    after_c = scoped[c_idx + 1 :]
                    if any(bar.close > b.price for bar in after_c):
                        continue
                    if any(bar.close > a.price + invalid_pierce for bar in after_c):
                        continue
                    # Ensure C is distinct from the very last unconfirmed edge if still crashing without pullback?
                    # Actually C can be recent as long as entry TF shows pullback candles.
                    c_pivot = Pivot(index=c_idx, timestamp=c_candle.timestamp, price=c_candle.low, kind="low")
                else:
                    if (a.price - b.price) < min_ab:
                        continue
                    post_b = scoped[b.index + 1 :]
                    if len(post_b) < 2:
                        continue
                    c_rel = max(range(len(post_b)), key=lambda idx: post_b[idx].high)
                    c_idx = b.index + 1 + c_rel
                    c_candle = scoped[c_idx]
                    if c_candle.high <= a.price + min_bos:
                        continue
                    if require_bos_close:
                        if not any(bar.close > a.price for bar in scoped[b.index + 1 : c_idx + 1]):
                            continue
                    after_c = scoped[c_idx + 1 :]
                    if any(bar.close < b.price for bar in after_c):
                        continue
                    if any(bar.close < a.price - invalid_pierce for bar in after_c):
                        continue
                    c_pivot = Pivot(index=c_idx, timestamp=c_candle.timestamp, price=c_candle.high, kind="high")

                # Deduplicate nearly identical A levels
                rounded_a = round(a.price, 4)
                if any(abs(rounded_a - prev_a) <= 0.15 * atr for prev_a in seen_a_levels):
                    continue
                seen_a_levels.add(rounded_a)

                found.append(
                    StructureABCD(
                        symbol=symbol,
                        direction=direction,
                        structure_tf=structure_tf,
                        a=a,
                        b=b,
                        c=c_pivot,
                        a_level=a.price,
                        atr=atr,
                    )
                )
                break

        results.extend(found)

    return results


def _compute_sl_tp(
    direction: Direction,
    last_candle: Candle,
    rr_ratio: float,
    sl_buffer_pct: float,
    min_risk_pct: float,
    max_risk_pct: float,
) -> tuple[float, float, float] | None:
    """
    Exact user rules:
      - Entry: close of confirmation candle (= open of new candle after pattern)
      - Stop Loss: last candle high (bearish) / last candle low (bullish)
      - Take Profit: 1:5 risk-to-reward
    """
    entry = last_candle.close
    if entry <= 0:
        return None
    if direction == "bearish":
        sl = last_candle.high * (1.0 + sl_buffer_pct)
        risk = sl - entry
        if risk <= 0:
            return None
        tp = entry - rr_ratio * risk
    else:
        sl = last_candle.low * (1.0 - sl_buffer_pct)
        risk = entry - sl
        if risk <= 0:
            return None
        tp = entry + rr_ratio * risk

    risk_pct = risk / entry
    if risk_pct < min_risk_pct:
        return None
    if max_risk_pct > 0 and risk_pct > max_risk_pct:
        return None
    return entry, sl, tp


def evaluate_entry_signals(
    symbol: str,
    display_name: str,
    entry_tf: str,
    entry_candles: Sequence[Candle],
    structures: Sequence[StructureABCD],
    data_source: str,
    strategy_cfg: dict[str, Any] | None = None,
    patterns_cfg: dict[str, Any] | None = None,
    decimals: int = 2,
    check_indices: Sequence[int] | None = None,
    htf_candles: Sequence[Candle] | None = None,
    sessions_cfg: dict[str, Any] | None = None,
) -> list[TradeSignal]:
    """
    Check closed `entry_candles` (5m or 3m) for qualifying point D confirmation
    patterns at any active A-B-C structure level.
    """
    cfg = strategy_cfg or {}
    rr_ratio = float(cfg.get("risk_reward", 5.0))
    partial_tp_rr_raw = cfg.get("partial_tp_rr")
    partial_tp_rr = float(partial_tp_rr_raw) if partial_tp_rr_raw else None
    partial_tp_pct = int(cfg.get("partial_tp_pct", 50))
    move_sl_to_be = bool(cfg.get("move_sl_to_be_at_partial", True))
    sl_buffer_pct = float(cfg.get("sl_buffer_pct", 0.0))
    min_risk_pct = float(cfg.get("min_risk_pct", 0.0001))
    max_risk_pct = float(cfg.get("max_risk_pct", 0.02))
    retest_atr_mult = float(cfg.get("retest_atr_mult", 0.45))
    retest_pct_min = float(cfg.get("retest_pct_min", 0.0008))
    max_pierce_atr_mult = float(cfg.get("max_pierce_atr_mult", 1.0))
    min_bars_since_c = int(cfg.get("min_bars_since_c", 2))
    freshness = int(cfg.get("signal_freshness_bars", 2))
    require_htf_trend = bool(cfg.get("require_htf_trend", False))
    htf_ema_period = int(cfg.get("htf_ema_period", 20))

    if len(entry_candles) < 15 or not structures:
        return []

    htf_ema_val: float | None = None
    htf_last_close: float | None = None
    if htf_candles:
        htf_ema_val = compute_ema(htf_candles, htf_ema_period)
        htf_last_close = htf_candles[-1].close
    if require_htf_trend and (htf_ema_val is None or htf_last_close is None):
        return []

    if check_indices is None:
        start = max(2, len(entry_candles) - freshness)
        indices = list(range(len(entry_candles) - 1, start - 1, -1))
    else:
        indices = list(check_indices)

    signals: list[TradeSignal] = []

    for struct in structures:
        # 1h EMA trend alignment filter (only trade WITH higher-timeframe trend)
        if require_htf_trend and htf_ema_val is not None and htf_last_close is not None:
            if struct.direction == "bearish" and htf_last_close >= htf_ema_val:
                continue
            if struct.direction == "bullish" and htf_last_close <= htf_ema_val:
                continue

        a_lvl = struct.a_level
        c_ts = struct.c.timestamp

        for idx in indices:
            if idx < 2 or idx >= len(entry_candles):
                continue
            last_candle = entry_candles[idx]
            if last_candle.timestamp <= c_ts:
                continue
            if sessions_cfg and not is_session_allowed(last_candle.timestamp, sessions_cfg):
                continue

            entry_atr = compute_atr(entry_candles[: idx + 1], period=14)
            zone = max(entry_atr * retest_atr_mult, a_lvl * retest_pct_min)
            max_pierce = max(entry_atr * max_pierce_atr_mult, a_lvl * retest_pct_min * 1.5)

            matches = detect_patterns_at(entry_candles, idx, struct.direction, patterns_cfg)
            if not matches:
                continue

            # Verify the pullback actually came from the BOS side of A after point C
            bars_after_c = [
                bar for bar in entry_candles[:idx] if bar.timestamp > c_ts
            ]
            if len(bars_after_c) < min_bars_since_c:
                continue

            if struct.direction == "bearish":
                approached_from_below = any(bar.low < a_lvl - zone * 0.5 for bar in bars_after_c)
                if not approached_from_below:
                    continue
            else:
                approached_from_above = any(bar.high > a_lvl + zone * 0.5 for bar in bars_after_c)
                if not approached_from_above:
                    continue

            # Pick the strongest match priority (Engulfing > Star > Hammer/Inverted Hammer)
            for match in matches:
                pat_high = max(c.high for c in match.candles)
                pat_low = min(c.low for c in match.candles)

                if struct.direction == "bearish":
                    touched_a = (pat_high >= a_lvl - zone) and (pat_low <= a_lvl + zone)
                    not_blown_through = pat_high <= a_lvl + max_pierce
                    closed_respecting = last_candle.close <= a_lvl + zone * 0.5
                    if not (touched_a and not_blown_through and closed_respecting):
                        continue
                else:
                    touched_a = (pat_low <= a_lvl + zone) and (pat_high >= a_lvl - zone)
                    not_blown_through = pat_low >= a_lvl - max_pierce
                    closed_respecting = last_candle.close >= a_lvl - zone * 0.5
                    if not (touched_a and not_blown_through and closed_respecting):
                        continue

                levels = _compute_sl_tp(
                    direction=struct.direction,
                    last_candle=last_candle,
                    rr_ratio=rr_ratio,
                    sl_buffer_pct=sl_buffer_pct,
                    min_risk_pct=min_risk_pct,
                    max_risk_pct=max_risk_pct,
                )
                if levels is None:
                    continue
                entry, sl, tp = levels
                risk_dist = abs(entry - sl)
                partial_tp = None
                if partial_tp_rr and 0 < partial_tp_rr < rr_ratio:
                    partial_tp = (
                        entry - partial_tp_rr * risk_dist
                        if struct.direction == "bearish"
                        else entry + partial_tp_rr * risk_dist
                    )

                # Slice a clean context window around the entry for chart rendering
                chart_start = max(0, idx - 60)
                chart_candles = tuple(entry_candles[chart_start : idx + 1])
                pattern_idxs = tuple(range(match.start_index - chart_start, match.end_index - chart_start + 1))

                signals.append(
                    TradeSignal(
                        symbol=symbol,
                        display_name=display_name,
                        direction=struct.direction,
                        structure_tf=struct.structure_tf,
                        entry_tf=entry_tf,
                        pattern_name=match.name,
                        structure=struct,
                        d_timestamp=last_candle.timestamp,
                        d_high=pat_high,
                        d_low=pat_low,
                        entry=entry,
                        stop_loss=sl,
                        take_profit=tp,
                        risk_reward=rr_ratio,
                        session=classify_session(last_candle.timestamp),
                        data_source=data_source,
                        decimals=decimals,
                        partial_tp=partial_tp,
                        partial_tp_rr=partial_tp_rr if partial_tp is not None else None,
                        partial_tp_pct=partial_tp_pct,
                        move_sl_to_be=move_sl_to_be,
                        htf_ema_period=htf_ema_period if htf_ema_val is not None else None,
                        htf_ema_value=htf_ema_val,
                        candles_for_chart=chart_candles,
                        pattern_indices=pattern_idxs,
                    )
                )
                break  # Only emit highest-priority pattern per structure & candle

    return signals
