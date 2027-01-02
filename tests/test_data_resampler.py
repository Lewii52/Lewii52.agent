from datetime import datetime, timedelta, timezone

from src.data_fetcher import drop_forming_candle, resample_candles
from src.models import Candle


def test_resample_1m_to_3m_drops_incomplete():
    base = datetime(2026, 12, 31, 7, 0, tzinfo=timezone.utc)
    bars_1m = [
        Candle(base + timedelta(minutes=0), 100, 102, 99, 101, 10),
        Candle(base + timedelta(minutes=1), 101, 105, 100, 104, 20),
        Candle(base + timedelta(minutes=2), 104, 104.5, 98, 103, 30),
        # Second 3m bucket (still forming at 07:04:30)
        Candle(base + timedelta(minutes=3), 103, 106, 102, 105, 15),
    ]
    now = base + timedelta(minutes=4, seconds=30)
    bars_3m = resample_candles(bars_1m, "3m", now_utc=now, drop_incomplete=True)
    assert len(bars_3m) == 1
    b = bars_3m[0]
    assert b.timestamp == base
    assert b.open == 100
    assert b.high == 105
    assert b.low == 98
    assert b.close == 103
    assert b.volume == 60


def test_drop_forming_candle():
    base = datetime(2026, 12, 31, 7, 0, tzinfo=timezone.utc)
    bars = [
        Candle(base, 1, 2, 1, 2),
        Candle(base + timedelta(minutes=5), 2, 3, 2, 3),
    ]
    closed = drop_forming_candle(bars, "5m", now_utc=base + timedelta(minutes=8))
    assert len(closed) == 1
    assert closed[0].timestamp == base


def test_fetch_hyperliquid_and_okx_parse(monkeypatch):
    from unittest.mock import MagicMock
    from src import data_fetcher

    base = datetime(2027, 1, 2, 7, 0, tzinfo=timezone.utc)
    ts_closed_ms = int((base - timedelta(minutes=10)).timestamp() * 1000)
    ts_forming_ms = int((base - timedelta(minutes=2)).timestamp() * 1000)

    fake_hl = MagicMock()
    fake_hl.json.return_value = [
        {"t": ts_closed_ms, "o": "26750", "h": "26770", "l": "26740", "c": "26760", "v": "12.5"},
        {"t": ts_forming_ms, "o": "26760", "h": "26765", "l": "26755", "c": "26758", "v": "3.0"},
    ]
    monkeypatch.setattr(data_fetcher.requests, "post", lambda *a, **kw: fake_hl)
    hl_bars = data_fetcher._fetch_hyperliquid("xyz:XYZ100", "5m", now_utc=base)
    assert len(hl_bars) == 1
    assert hl_bars[0].close == 26760.0
    assert hl_bars[0].volume == 12.5

    fake_okx = MagicMock()
    fake_okx.json.return_value = {
        "code": "0",
        "data": [
            [str(ts_forming_ms), "46910", "46920", "46900", "46915", "2.0"],
            [str(ts_closed_ms), "46880", "46910", "46870", "46905", "8.4"],
        ],
    }
    monkeypatch.setattr(data_fetcher.requests, "get", lambda *a, **kw: fake_okx)
    okx_bars = data_fetcher._fetch_okx("BTC-USDT", "5m", now_utc=base)
    assert len(okx_bars) == 1
    assert okx_bars[0].close == 46905.0
    assert okx_bars[0].volume == 8.4
