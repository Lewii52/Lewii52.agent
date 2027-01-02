from __future__ import annotations

from typing import Any, Sequence

from .models import Candle, Direction, PatternMatch


def compute_atr(candles: Sequence[Candle], period: int = 14) -> float:
    """Compute a simple ATR over the most recent `period` candles."""
    if len(candles) < 2:
        return candles[-1].range if candles else 0.0
    trs: list[float] = []
    start = max(1, len(candles) - period)
    for i in range(start, len(candles)):
        curr = candles[i]
        prev_close = candles[i - 1].close
        tr = max(
            curr.high - curr.low,
            abs(curr.high - prev_close),
            abs(curr.low - prev_close),
        )
        trs.append(tr)
    return sum(trs) / len(trs) if trs else 0.0


def _avg_body(candles: Sequence[Candle], end_index: int, window: int = 14) -> float:
    start = max(0, end_index - window)
    bodies = [c.body for c in candles[start:end_index] if c.range > 0]
    return sum(bodies) / len(bodies) if bodies else 0.0


def is_bearish_engulfing(
    prev: Candle,
    curr: Candle,
    avg_body: float,
    tolerance_pct: float = 0.0002,
    min_body_ratio: float = 0.35,
) -> bool:
    if prev.range <= 0 or curr.range <= 0:
        return False
    if not (prev.is_bullish and curr.is_bearish):
        return False
    if curr.body < min_body_ratio * curr.range:
        return False
    if prev.body <= 0 or curr.body <= prev.body:
        return False
    if avg_body > 0 and curr.body < 0.5 * avg_body:
        return False
    tol = curr.close * tolerance_pct
    return (curr.open >= prev.close - tol) and (curr.close <= prev.open + tol)


def is_bullish_engulfing(
    prev: Candle,
    curr: Candle,
    avg_body: float,
    tolerance_pct: float = 0.0002,
    min_body_ratio: float = 0.35,
) -> bool:
    if prev.range <= 0 or curr.range <= 0:
        return False
    if not (prev.is_bearish and curr.is_bullish):
        return False
    if curr.body < min_body_ratio * curr.range:
        return False
    if prev.body <= 0 or curr.body <= prev.body:
        return False
    if avg_body > 0 and curr.body < 0.5 * avg_body:
        return False
    tol = curr.close * tolerance_pct
    return (curr.open <= prev.close + tol) and (curr.close >= prev.open - tol)


def is_inverted_hammer(
    curr: Candle,
    atr: float,
    wick_to_body: float = 2.0,
    max_body_ratio: float = 0.38,
    max_opp_wick_ratio: float = 0.25,
    min_range_atr_mult: float = 0.5,
) -> bool:
    """Bearish long-upper-wick rejection candle (shooting star / inverted hammer at point D)."""
    if curr.range <= 0:
        return False
    if atr > 0 and curr.range < min_range_atr_mult * atr:
        return False
    if curr.body > max_body_ratio * curr.range:
        return False
    if curr.lower_wick > max_opp_wick_ratio * curr.range:
        return False
    effective_body = max(curr.body, 0.08 * curr.range)
    return curr.upper_wick >= wick_to_body * effective_body


def is_hammer(
    curr: Candle,
    atr: float,
    wick_to_body: float = 2.0,
    max_body_ratio: float = 0.38,
    max_opp_wick_ratio: float = 0.25,
    min_range_atr_mult: float = 0.5,
) -> bool:
    """Bullish long-lower-wick rejection candle (hammer at point D)."""
    if curr.range <= 0:
        return False
    if atr > 0 and curr.range < min_range_atr_mult * atr:
        return False
    if curr.body > max_body_ratio * curr.range:
        return False
    if curr.upper_wick > max_opp_wick_ratio * curr.range:
        return False
    effective_body = max(curr.body, 0.08 * curr.range)
    return curr.lower_wick >= wick_to_body * effective_body


def is_evening_star(
    c1: Candle,
    c2: Candle,
    c3: Candle,
    avg_body: float,
    outer_body_ratio: float = 0.40,
    mid_max_body_ratio: float = 0.45,
) -> bool:
    """3-candle bearish reversal: strong bullish -> small star -> bearish closing past c1 midpoint."""
    if c1.range <= 0 or c2.range <= 0 or c3.range <= 0:
        return False
    if not (c1.is_bullish and c3.is_bearish):
        return False
    if c1.body < outer_body_ratio * c1.range or c3.body < outer_body_ratio * c3.range:
        return False
    if avg_body > 0 and c1.body < 0.6 * avg_body:
        return False
    if c2.body > mid_max_body_ratio * c1.body:
        return False
    if c2.body > 0.50 * c2.range:
        return False
    # Star should sit near the upper edge of the move
    if max(c2.open, c2.close) < c1.body_mid:
        return False
    return c3.close < c1.body_mid


def is_morning_star(
    c1: Candle,
    c2: Candle,
    c3: Candle,
    avg_body: float,
    outer_body_ratio: float = 0.40,
    mid_max_body_ratio: float = 0.45,
) -> bool:
    """3-candle bullish reversal: strong bearish -> small star -> bullish closing past c1 midpoint."""
    if c1.range <= 0 or c2.range <= 0 or c3.range <= 0:
        return False
    if not (c1.is_bearish and c3.is_bullish):
        return False
    if c1.body < outer_body_ratio * c1.range or c3.body < outer_body_ratio * c3.range:
        return False
    if avg_body > 0 and c1.body < 0.6 * avg_body:
        return False
    if c2.body > mid_max_body_ratio * c1.body:
        return False
    if c2.body > 0.50 * c2.range:
        return False
    # Star should sit near the lower edge of the move
    if min(c2.open, c2.close) > c1.body_mid:
        return False
    return c3.close > c1.body_mid


def detect_patterns_at(
    candles: Sequence[Candle],
    end_index: int,
    direction: Direction,
    cfg: dict[str, Any] | None = None,
) -> list[PatternMatch]:
    """Detect all qualifying reversal patterns ending at `end_index` (closed candle)."""
    if end_index < 0 or end_index >= len(candles):
        return []
    p = cfg or {}
    enabled = set(p.get("enabled", ["engulfing", "hammer", "star"]))
    tol_pct = float(p.get("engulfing_tolerance_pct", 0.0002))
    min_body_ratio = float(p.get("min_body_ratio", 0.35))
    wick_to_body = float(p.get("hammer_wick_to_body", 2.0))
    hammer_max_body = float(p.get("hammer_max_body_ratio", 0.38))
    hammer_max_opp = float(p.get("hammer_max_opp_wick_ratio", 0.25))
    hammer_min_range_atr = float(p.get("hammer_min_range_atr_mult", 0.5))
    star_outer = float(p.get("star_outer_body_ratio", 0.40))
    star_mid_max = float(p.get("star_mid_max_body_ratio", 0.45))

    window_end = end_index + 1
    atr = compute_atr(candles[:window_end], period=14)
    avg_body = _avg_body(candles, end_index, window=14)
    matches: list[PatternMatch] = []

    curr = candles[end_index]

    if direction == "bearish":
        if "engulfing" in enabled and end_index >= 1:
            prev = candles[end_index - 1]
            if is_bearish_engulfing(prev, curr, avg_body, tol_pct, min_body_ratio):
                matches.append(
                    PatternMatch(
                        name="Bearish Engulfing",
                        direction="bearish",
                        start_index=end_index - 1,
                        end_index=end_index,
                        candles=(prev, curr),
                    )
                )
        if "hammer" in enabled or "inverted_hammer" in enabled:
            if is_inverted_hammer(
                curr,
                atr,
                wick_to_body=wick_to_body,
                max_body_ratio=hammer_max_body,
                max_opp_wick_ratio=hammer_max_opp,
                min_range_atr_mult=hammer_min_range_atr,
            ):
                matches.append(
                    PatternMatch(
                        name="Inverted Hammer",
                        direction="bearish",
                        start_index=end_index,
                        end_index=end_index,
                        candles=(curr,),
                    )
                )
        if "star" in enabled and end_index >= 2:
            c1, c2 = candles[end_index - 2], candles[end_index - 1]
            if is_evening_star(c1, c2, curr, avg_body, star_outer, star_mid_max):
                matches.append(
                    PatternMatch(
                        name="Evening Star",
                        direction="bearish",
                        start_index=end_index - 2,
                        end_index=end_index,
                        candles=(c1, c2, curr),
                    )
                )
    else:
        if "engulfing" in enabled and end_index >= 1:
            prev = candles[end_index - 1]
            if is_bullish_engulfing(prev, curr, avg_body, tol_pct, min_body_ratio):
                matches.append(
                    PatternMatch(
                        name="Bullish Engulfing",
                        direction="bullish",
                        start_index=end_index - 1,
                        end_index=end_index,
                        candles=(prev, curr),
                    )
                )
        if "hammer" in enabled or "bullish_hammer" in enabled:
            if is_hammer(
                curr,
                atr,
                wick_to_body=wick_to_body,
                max_body_ratio=hammer_max_body,
                max_opp_wick_ratio=hammer_max_opp,
                min_range_atr_mult=hammer_min_range_atr,
            ):
                matches.append(
                    PatternMatch(
                        name="Hammer",
                        direction="bullish",
                        start_index=end_index,
                        end_index=end_index,
                        candles=(curr,),
                    )
                )
        if "star" in enabled and end_index >= 2:
            c1, c2 = candles[end_index - 2], candles[end_index - 1]
            if is_morning_star(c1, c2, curr, avg_body, star_outer, star_mid_max):
                matches.append(
                    PatternMatch(
                        name="Morning Star",
                        direction="bullish",
                        start_index=end_index - 2,
                        end_index=end_index,
                        candles=(c1, c2, curr),
                    )
                )

    return matches
