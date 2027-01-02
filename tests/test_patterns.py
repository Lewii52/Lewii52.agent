from datetime import datetime, timedelta, timezone

from src.models import Candle
from src.patterns import detect_patterns_at


def _bar(i: int, o: float, h: float, l: float, c: float) -> Candle:
    base = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    return Candle(timestamp=base + timedelta(minutes=5 * i), open=o, high=h, low=l, close=c, volume=10.0)


def _baseline(n: int = 16, start_price: float = 100.0) -> list[Candle]:
    bars = []
    for i in range(n):
        o = start_price + (i % 2) * 0.2
        c = o + (0.8 if i % 2 == 0 else -0.8)
        bars.append(_bar(i, o, max(o, c) + 0.3, min(o, c) - 0.3, c))
    return bars


def test_bearish_engulfing():
    bars = _baseline()
    bars.append(_bar(16, 100.0, 101.2, 99.9, 101.0))  # bullish
    bars.append(_bar(17, 101.1, 101.8, 99.4, 99.6))   # bearish engulfing
    matches = detect_patterns_at(bars, 17, "bearish")
    assert any(m.name == "Bearish Engulfing" for m in matches)
    assert not detect_patterns_at(bars, 17, "bullish")


def test_bullish_engulfing():
    bars = _baseline()
    bars.append(_bar(16, 101.0, 101.1, 99.8, 100.0))  # bearish
    bars.append(_bar(17, 99.9, 101.5, 99.3, 101.3))   # bullish engulfing
    matches = detect_patterns_at(bars, 17, "bullish")
    assert any(m.name == "Bullish Engulfing" for m in matches)
    assert not detect_patterns_at(bars, 17, "bearish")


def test_inverted_hammer_bearish():
    bars = _baseline()
    # Small body near bottom, long upper wick, tiny lower wick
    bars.append(_bar(16, 100.2, 103.5, 99.9, 100.0))
    matches = detect_patterns_at(bars, 16, "bearish")
    assert any(m.name == "Inverted Hammer" for m in matches)


def test_hammer_bullish():
    bars = _baseline()
    # Small body near top, long lower wick, tiny upper wick
    bars.append(_bar(16, 100.0, 100.3, 96.5, 100.2))
    matches = detect_patterns_at(bars, 16, "bullish")
    assert any(m.name == "Hammer" for m in matches)


def test_evening_star():
    bars = _baseline()
    bars.append(_bar(16, 100.0, 102.6, 99.9, 102.4))  # strong bullish
    bars.append(_bar(17, 102.4, 103.3, 102.0, 102.5)) # small star
    bars.append(_bar(18, 102.4, 102.5, 100.4, 100.6)) # strong bearish below midpoint (101.2)
    matches = detect_patterns_at(bars, 18, "bearish")
    assert any(m.name == "Evening Star" for m in matches)


def test_morning_star():
    bars = _baseline()
    bars.append(_bar(16, 102.4, 102.5, 99.8, 100.0))  # strong bearish
    bars.append(_bar(17, 100.0, 100.4, 99.1, 99.9))   # small star
    bars.append(_bar(18, 100.0, 102.0, 99.9, 101.8))  # strong bullish above midpoint (101.2)
    matches = detect_patterns_at(bars, 18, "bullish")
    assert any(m.name == "Morning Star" for m in matches)


def test_inverted_hammer_only_excludes_bullish_hammer():
    cfg = {"enabled": ["engulfing", "inverted_hammer"]}
    bars_inv = _baseline()
    bars_inv.append(_bar(16, 100.2, 103.5, 99.9, 100.0))
    assert any(m.name == "Inverted Hammer" for m in detect_patterns_at(bars_inv, 16, "bearish", cfg))

    bars_ham = _baseline()
    bars_ham.append(_bar(16, 100.0, 100.3, 96.5, 100.2))
    assert not any(m.name == "Hammer" for m in detect_patterns_at(bars_ham, 16, "bullish", cfg))
