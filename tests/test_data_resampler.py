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
