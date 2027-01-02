from datetime import datetime, timedelta, timezone

import pytest

from src.models import Candle
from src.strategy import classify_session, detect_abcd_structures, evaluate_entry_signals


def _make_series(closes: list[float], tf_min: int = 15, start: datetime | None = None, wick: float = 0.5) -> list[Candle]:
    base = start or datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)
    bars: list[Candle] = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c + 0.1
        h = max(o, c) + wick
        l = min(o, c) - wick
        bars.append(Candle(timestamp=base + timedelta(minutes=tf_min * i), open=o, high=h, low=l, close=c, volume=100.0))
    return bars


def test_bearish_abcd_and_point_d_1to5_rr():
    # Mirror Screenshot 1: A (swing low ~3617) -> B (swing high ~3643) -> C (BOS low ~3586) -> D retest (~3617)
    s_closes = [
        3630, 3628, 3626, 3624, 3622,
        3617,  # A (index 5, low ~3616.5)
        3621, 3626, 3632, 3638,
        3643,  # B (index 10, high ~3643.5)
        3637, 3630, 3623, 3615, 3608, 3600, 3593,
        3586,  # C (index 18, low ~3585.5, breaks below A)
        3592, 3598, 3604, 3610, 3614, 3616,
    ]
    struct_bars = _make_series(s_closes, tf_min=15)
    structs = detect_abcd_structures("XAUUSD", struct_bars, "15m", strategy_cfg={"pivot_left": 2, "pivot_right": 2})
    bear_structs = [s for s in structs if s.direction == "bearish"]
    assert len(bear_structs) >= 1
    st = bear_structs[0]
    assert st.a.price == pytest.approx(3616.5, abs=1.0)
    assert st.b.price == pytest.approx(3643.5, abs=1.0)
    assert st.c.price < st.a.price

    # Build 5m entry bars up to point D with a crisp bearish engulfing rejecting level A
    base_e = struct_bars[18].timestamp + timedelta(minutes=5)
    e_bars: list[Candle] = []
    px = 3588.0
    for i in range(18):
        nxt = px + 1.5
        e_bars.append(Candle(base_e + timedelta(minutes=5 * i), px, nxt + 0.5, px - 0.5, nxt, 50.0))
        px = nxt
    # At index 18: bullish candle poking slightly into A (~3616.5)
    t18 = base_e + timedelta(minutes=5 * 18)
    e_bars.append(Candle(t18, 3614.0, 3617.0, 3613.5, 3616.5, 60.0))
    # At index 19: bearish engulfing rejecting A with high=3618.8, close=3613.0
    t19 = base_e + timedelta(minutes=5 * 19)
    e_bars.append(Candle(t19, 3616.8, 3618.8, 3612.8, 3613.0, 80.0))

    signals = evaluate_entry_signals(
        symbol="XAUUSD",
        display_name="XAUUSD (Gold)",
        entry_tf="5m",
        entry_candles=e_bars,
        structures=[st],
        data_source="TestFeed",
        strategy_cfg={"risk_reward": 5.0, "signal_freshness_bars": 2},
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.direction == "bearish"
    assert sig.pattern_name == "Bearish Engulfing"
    assert sig.entry == pytest.approx(3613.0)
    assert sig.stop_loss == pytest.approx(3618.8)  # exact last candle high
    expected_risk = 3618.8 - 3613.0
    assert sig.take_profit == pytest.approx(3613.0 - 5.0 * expected_risk)  # exact 1:5 RR


def test_bullish_abcd_and_point_d_1to5_rr():
    # Exact mirror image: A (swing high) -> B (swing low) -> C (breaks above A) -> D retests A from above
    s_closes = [
        100, 102, 104, 106, 108,
        112,  # A (swing high ~112.5)
        108, 104, 100, 96,
        92,   # B (swing low ~91.5)
        97, 102, 108, 114, 119, 124,
        128,  # C (breaks above A)
        124, 120, 117, 115, 113,
    ]
    struct_bars = _make_series(s_closes, tf_min=15)
    structs = detect_abcd_structures("BTCUSD", struct_bars, "15m", strategy_cfg={"pivot_left": 2, "pivot_right": 2})
    bull_structs = [s for s in structs if s.direction == "bullish"]
    assert len(bull_structs) >= 1
    st = bull_structs[0]
    assert st.c.price > st.a.price

    base_e = struct_bars[17].timestamp + timedelta(minutes=5)
    e_bars: list[Candle] = []
    px = 127.0
    for i in range(16):
        nxt = px - 0.8
        e_bars.append(Candle(base_e + timedelta(minutes=5 * i), px, px + 0.4, nxt - 0.4, nxt, 50.0))
        px = nxt
    t16 = base_e + timedelta(minutes=5 * 16)
    e_bars.append(Candle(t16, 114.2, 114.5, 112.2, 112.6, 60.0))
    t17 = base_e + timedelta(minutes=5 * 17)
    # Bullish engulfing off A (~112.5), low = 111.5, close = 114.8
    e_bars.append(Candle(t17, 112.4, 115.0, 111.5, 114.8, 90.0))

    signals = evaluate_entry_signals(
        symbol="BTCUSD",
        display_name="BTCUSD",
        entry_tf="5m",
        entry_candles=e_bars,
        structures=[st],
        data_source="TestFeed",
        strategy_cfg={"risk_reward": 5.0, "retest_atr_mult": 1.0, "max_risk_pct": 0.05},
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.direction == "bullish"
    assert sig.stop_loss == pytest.approx(111.5)  # exact last candle low
    assert sig.take_profit == pytest.approx(114.8 + 5.0 * (114.8 - 111.5))


def test_session_classification_all_sessions():
    assert classify_session(datetime(2026, 12, 30, 3, 0, tzinfo=timezone.utc)) == "Asia"
    assert classify_session(datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)) == "London"
    assert classify_session(datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)) == "London / New York Overlap"
    assert classify_session(datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc)) == "New York"
    assert classify_session(datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)) == "Weekend / 24/7 Crypto"


def test_a2_session_trend_and_partial_tp():
    from src.strategy import is_session_allowed

    sess_cfg = {"mode": "filtered", "allowed": ["London / New York Overlap", "New York"]}
    assert not is_session_allowed(datetime(2026, 12, 30, 3, 0, tzinfo=timezone.utc), sess_cfg)   # Asia
    assert not is_session_allowed(datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc), sess_cfg)   # London
    assert is_session_allowed(datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc), sess_cfg)      # Overlap
    assert is_session_allowed(datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc), sess_cfg)      # NY
    assert not is_session_allowed(datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc), sess_cfg)  # Weekend

    # Bearish ABCD structure
    s_closes = [
        3630, 3628, 3626, 3624, 3622, 3617,
        3621, 3626, 3632, 3638, 3643,
        3637, 3630, 3623, 3615, 3608, 3600, 3593, 3586,
        3592, 3598, 3604, 3610, 3614, 3616,
    ]
    struct_bars = _make_series(s_closes, tf_min=15, start=datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc))
    st = [s for s in detect_abcd_structures("BTCUSD", struct_bars, "15m", strategy_cfg={"pivot_left": 2, "pivot_right": 2}) if s.direction == "bearish"][0]

    # Entry bars during London/NY Overlap (14:00 UTC)
    base_e = datetime(2026, 12, 30, 13, 0, tzinfo=timezone.utc)
    e_bars: list[Candle] = []
    px = 3588.0
    for i in range(18):
        nxt = px + 1.5
        e_bars.append(Candle(base_e + timedelta(minutes=5 * i), px, nxt + 0.5, px - 0.5, nxt, 50.0))
        px = nxt
    e_bars.append(Candle(base_e + timedelta(minutes=5 * 18), 3614.0, 3617.0, 3613.5, 3616.5, 60.0))
    e_bars.append(Candle(base_e + timedelta(minutes=5 * 19), 3616.8, 3618.8, 3612.8, 3613.0, 80.0))

    # Bullish 1h trend (close rising above EMA20) must BLOCK bearish setup
    htf_up = _make_series([3500 + i * 5 for i in range(25)], tf_min=60)
    assert evaluate_entry_signals(
        "BTCUSD", "BTCUSD", "5m", e_bars, [st], "Test",
        strategy_cfg={"risk_reward": 5.0, "partial_tp_rr": 3.0, "require_htf_trend": True, "htf_ema_period": 20},
        htf_candles=htf_up,
        sessions_cfg=sess_cfg,
    ) == []

    # Bearish 1h trend (close falling below EMA20) must ALLOW bearish setup + compute TP1 @ 1:3
    htf_dn = _make_series([3700 - i * 5 for i in range(25)], tf_min=60)
    sigs = evaluate_entry_signals(
        "BTCUSD", "BTCUSD", "5m", e_bars, [st], "Test",
        strategy_cfg={"risk_reward": 5.0, "partial_tp_rr": 3.0, "partial_tp_pct": 50, "move_sl_to_be_at_partial": True, "require_htf_trend": True, "htf_ema_period": 20},
        htf_candles=htf_dn,
        sessions_cfg=sess_cfg,
    )
    assert len(sigs) == 1
    sig = sigs[0]
    risk = sig.stop_loss - sig.entry
    assert sig.partial_tp == pytest.approx(sig.entry - 3.0 * risk)
    assert sig.take_profit == pytest.approx(sig.entry - 5.0 * risk)
    assert sig.partial_tp_pct == 50
    assert sig.move_sl_to_be is True
    assert sig.htf_ema_period == 20
