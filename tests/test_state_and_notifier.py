from datetime import datetime, timedelta, timezone

from src.charts import render_signal_chart
from src.models import Candle, Pivot, StructureABCD, TradeSignal
from src.notifier import format_signal_message
from src.state import SignalState


def test_state_persist_and_prune(tmp_path):
    path = tmp_path / "state.json"
    now = datetime(2026, 12, 31, 7, 0, tzinfo=timezone.utc)
    st = SignalState(path=path, ttl_hours=24)
    st.mark("old-key", now_utc=now - timedelta(hours=30))
    st.mark("fresh-key", now_utc=now - timedelta(hours=1))
    st.save(now_utc=now)

    st2 = SignalState(path=path, ttl_hours=24)
    assert not st2.has("old-key")
    assert st2.has("fresh-key")


def test_format_message_and_chart_render():
    base = datetime(2026, 12, 30, 22, 0, tzinfo=timezone.utc)
    bars = tuple(
        Candle(base + timedelta(minutes=5 * i), 3600 + i * 0.5, 3602 + i * 0.5, 3599 + i * 0.5, 3601 + i * 0.5, 50)
        for i in range(25)
    )
    struct = StructureABCD(
        symbol="XAUUSD",
        direction="bearish",
        structure_tf="15m",
        a=Pivot(2, base + timedelta(minutes=10), 3616.83, "low"),
        b=Pivot(6, base + timedelta(minutes=30), 3642.0, "high"),
        c=Pivot(14, base + timedelta(minutes=70), 3586.0, "low"),
        a_level=3616.83,
        atr=4.0,
    )
    sig = TradeSignal(
        symbol="XAUUSD",
        display_name="XAUUSD (Gold)",
        direction="bearish",
        structure_tf="15m",
        entry_tf="5m",
        pattern_name="Bearish Engulfing",
        structure=struct,
        d_timestamp=bars[-1].timestamp,
        d_high=3618.5,
        d_low=3612.0,
        entry=3612.5,
        stop_loss=3618.5,
        take_profit=3582.5,
        risk_reward=5.0,
        session="New York",
        data_source="Coinbase BTC-USD",
        decimals=2,
        partial_tp=3594.5,
        partial_tp_rr=3.0,
        partial_tp_pct=50,
        move_sl_to_be=True,
        htf_ema_period=20,
        htf_ema_value=3625.0,
        candles_for_chart=bars,
        pattern_indices=(23, 24),
    )
    msg = format_signal_message(sig, account_cfg={"starting_balance_usd": 50.0, "default_risk_pct": 2.0})
    assert "SELL SIGNAL" in msg
    assert "1:5" in msg
    assert "TP1 (50% @ 1:3)" in msg
    assert "move SL to Entry (BE)" in msg
    assert "1h Trend:" in msg
    assert "EMA20" in msg
    assert "$50 acct" in msg
    assert "$1.00" in msg
    assert "3618.50" in msg
    assert "3582.50" in msg

    png = render_signal_chart(sig)
    assert png.startswith(b"\x89PNG")
    assert len(png) > 10_000
