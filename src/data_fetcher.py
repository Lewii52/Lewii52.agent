from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Sequence

import requests

from .models import Candle

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ABCDSignalBot/1.0)"
}
REQUEST_TIMEOUT = 12


def _tf_to_seconds(tf: str) -> int:
    mapping = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}
    if tf not in mapping:
        raise ValueError(f"Unsupported timeframe: {tf}")
    return mapping[tf]


def resample_candles(
    candles_1m: Sequence[Candle],
    target_tf: str,
    now_utc: datetime | None = None,
    drop_incomplete: bool = True,
) -> list[Candle]:
    """Resample 1m candles into UTC-aligned OHLCV bars (e.g., exact 3m candles)."""
    bucket_sec = _tf_to_seconds(target_tf)
    if not candles_1m:
        return []
    ordered = sorted(candles_1m, key=lambda c: c.timestamp)
    buckets: dict[int, list[Candle]] = {}
    for c in ordered:
        epoch = int(c.timestamp.astimezone(timezone.utc).timestamp())
        b_start = (epoch // bucket_sec) * bucket_sec
        buckets.setdefault(b_start, []).append(c)

    now_epoch = int((now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).timestamp())
    result: list[Candle] = []
    for b_start in sorted(buckets):
        if drop_incomplete and (b_start + bucket_sec > now_epoch):
            continue
        group = buckets[b_start]
        result.append(
            Candle(
                timestamp=datetime.fromtimestamp(b_start, tz=timezone.utc),
                open=group[0].open,
                high=max(g.high for g in group),
                low=min(g.low for g in group),
                close=group[-1].close,
                volume=sum(g.volume for g in group),
            )
        )
    return result


def drop_forming_candle(
    candles: Sequence[Candle],
    tf: str,
    now_utc: datetime | None = None,
) -> list[Candle]:
    """Remove the still-forming candle at the end of a series so signals never repaint."""
    if not candles:
        return []
    bucket_sec = _tf_to_seconds(tf)
    now_epoch = int((now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).timestamp())
    closed: list[Candle] = []
    for c in sorted(candles, key=lambda x: x.timestamp):
        c_epoch = int(c.timestamp.astimezone(timezone.utc).timestamp())
        if c_epoch + bucket_sec <= now_epoch:
            closed.append(c)
    return closed


def _fetch_coinbase(product_id: str, timeframe: str, now_utc: datetime) -> list[Candle]:
    native_granularity = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
    if timeframe == "3m":
        raw = _fetch_coinbase(product_id, "1m", now_utc)
        return resample_candles(raw, "3m", now_utc=now_utc, drop_incomplete=True)
    if timeframe not in native_granularity:
        raise ValueError(f"Coinbase unsupported tf: {timeframe}")

    gran = native_granularity[timeframe]
    url = f"https://api.exchange.coinbase.com/products/{product_id}/candles"
    resp = requests.get(url, params={"granularity": gran}, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    rows = resp.json()
    if not isinstance(rows, list) or not rows:
        return []

    # Coinbase format: [time, low, high, open, close, volume] (newest first)
    candles = [
        Candle(
            timestamp=datetime.fromtimestamp(int(r[0]), tz=timezone.utc),
            open=float(r[3]),
            high=float(r[2]),
            low=float(r[1]),
            close=float(r[4]),
            volume=float(r[5]),
        )
        for r in rows
    ]
    return drop_forming_candle(candles, timeframe, now_utc=now_utc)


def _fetch_kraken(pair: str, timeframe: str, now_utc: datetime) -> list[Candle]:
    native_interval = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}
    if timeframe == "3m":
        raw = _fetch_kraken(pair, "1m", now_utc)
        return resample_candles(raw, "3m", now_utc=now_utc, drop_incomplete=True)
    if timeframe not in native_interval:
        raise ValueError(f"Kraken unsupported tf: {timeframe}")

    url = "https://api.kraken.com/0/public/OHLC"
    resp = requests.get(
        url,
        params={"pair": pair, "interval": native_interval[timeframe]},
        headers=DEFAULT_HEADERS,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("error"):
        raise RuntimeError(f"Kraken API error for {pair}: {payload['error']}")
    result = payload.get("result", {})
    rows = next((v for k, v in result.items() if k != "last" and isinstance(v, list)), [])
    if not rows:
        return []

    # Kraken format: [time, open, high, low, close, vwap, volume, count]
    candles = [
        Candle(
            timestamp=datetime.fromtimestamp(int(r[0]), tz=timezone.utc),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=float(r[6]),
        )
        for r in rows
    ]
    return drop_forming_candle(candles, timeframe, now_utc=now_utc)


def _fetch_yahoo(
    symbol: str,
    timeframe: str,
    now_utc: datetime,
    include_pre_post: bool = True,
) -> list[Candle]:
    if timeframe == "3m":
        raw = _fetch_yahoo(symbol, "1m", now_utc, include_pre_post=include_pre_post)
        return resample_candles(raw, "3m", now_utc=now_utc, drop_incomplete=True)

    range_map = {"1m": "2d", "5m": "5d", "15m": "5d", "30m": "1mo", "1h": "1mo"}
    if timeframe not in range_map:
        raise ValueError(f"Yahoo unsupported tf: {timeframe}")

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {
        "interval": timeframe,
        "range": range_map[timeframe],
        "includePrePost": "true" if include_pre_post else "false",
    }
    resp = requests.get(url, params=params, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    results = (data.get("chart") or {}).get("result") or []
    if not results:
        return []
    first = results[0]
    timestamps = first.get("timestamp") or []
    quotes = ((first.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []

    candles: list[Candle] = []
    for i, ts in enumerate(timestamps):
        if i >= len(opens) or i >= len(highs) or i >= len(lows) or i >= len(closes):
            continue
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        if None in (o, h, l, c):
            continue
        v = volumes[i] if i < len(volumes) and volumes[i] is not None else 0.0
        candles.append(
            Candle(
                timestamp=datetime.fromtimestamp(int(ts), tz=timezone.utc),
                open=float(o),
                high=float(h),
                low=float(l),
                close=float(c),
                volume=float(v),
            )
        )
    return drop_forming_candle(candles, timeframe, now_utc=now_utc)


def _fetch_okx(inst_id: str, timeframe: str, now_utc: datetime) -> list[Candle]:
    bar_map = {"1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H"}
    if timeframe not in bar_map:
        raise ValueError(f"OKX unsupported tf: {timeframe}")

    url = "https://www.okx.com/api/v5/market/candles"
    resp = requests.get(
        url,
        params={"instId": inst_id, "bar": bar_map[timeframe], "limit": 300},
        headers=DEFAULT_HEADERS,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != "0":
        raise RuntimeError(f"OKX API error for {inst_id}: {payload.get('msg')}")
    rows = payload.get("data") or []
    if not rows:
        return []

    # OKX format: [ts_ms, open, high, low, close, vol, ...]
    candles = [
        Candle(
            timestamp=datetime.fromtimestamp(int(r[0]) / 1000.0, tz=timezone.utc),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=float(r[5]),
        )
        for r in rows
    ]
    return drop_forming_candle(candles, timeframe, now_utc=now_utc)


def _fetch_hyperliquid(coin: str, timeframe: str, now_utc: datetime) -> list[Candle]:
    supported = {"1m": 24, "3m": 48, "5m": 96, "15m": 168, "30m": 336, "1h": 480}
    if timeframe not in supported:
        raise ValueError(f"Hyperliquid unsupported tf: {timeframe}")

    now_ms = int(now_utc.astimezone(timezone.utc).timestamp() * 1000)
    start_ms = now_ms - supported[timeframe] * 3600 * 1000
    url = "https://api.hyperliquid.xyz/info"
    body = {
        "type": "candleSnapshot",
        "req": {"coin": coin, "interval": timeframe, "startTime": start_ms, "endTime": now_ms},
    }
    resp = requests.post(url, json=body, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    rows = resp.json()
    if not isinstance(rows, list) or not rows:
        return []

    # Hyperliquid format: {"t": open_ms, "o": str, "h": str, "l": str, "c": str, "v": str}
    candles = [
        Candle(
            timestamp=datetime.fromtimestamp(int(r["t"]) / 1000.0, tz=timezone.utc),
            open=float(r["o"]),
            high=float(r["h"]),
            low=float(r["l"]),
            close=float(r["c"]),
            volume=float(r.get("v", 0.0)),
        )
        for r in rows
    ]
    return drop_forming_candle(candles, timeframe, now_utc=now_utc)


def fetch_with_fallback(
    providers: Sequence[dict[str, Any]],
    timeframe: str,
    min_bars: int = 30,
    now_utc: datetime | None = None,
) -> tuple[list[Candle], str]:
    """
    Fetch closed candles using the first working free provider in priority order.
    Returns (candles, provider_label). Raises RuntimeError if all providers fail.
    """
    now = now_utc or datetime.now(timezone.utc)
    errors: list[str] = []

    for prov in providers:
        p_type = prov["type"]
        sym = prov["symbol"]
        label = prov.get("label", f"{p_type}:{sym}")
        try:
            if p_type == "hyperliquid":
                candles = _fetch_hyperliquid(sym, timeframe, now)
            elif p_type == "okx":
                candles = _fetch_okx(sym, timeframe, now)
            elif p_type == "coinbase":
                candles = _fetch_coinbase(sym, timeframe, now)
            elif p_type == "kraken":
                candles = _fetch_kraken(sym, timeframe, now)
            elif p_type == "yahoo":
                candles = _fetch_yahoo(
                    sym,
                    timeframe,
                    now,
                    include_pre_post=bool(prov.get("include_pre_post", True)),
                )
            else:
                raise ValueError(f"Unknown provider type: {p_type}")

            if len(candles) >= min_bars:
                return candles, label
            errors.append(f"{label}: returned only {len(candles)} bars (need {min_bars})")
        except Exception as exc:
            errors.append(f"{label}: {exc}")
            logger.debug("Provider %s failed for %s: %s", label, timeframe, exc)

    raise RuntimeError(f"All free data providers failed for {timeframe}: " + " | ".join(errors))
