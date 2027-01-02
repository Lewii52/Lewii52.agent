from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

Direction = Literal["bullish", "bearish"]


@dataclass(frozen=True)
class Candle:
    timestamp: datetime  # UTC candle open time
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        return max(self.high - self.low, 0.0)

    @property
    def upper_wick(self) -> float:
        return max(self.high - max(self.open, self.close), 0.0)

    @property
    def lower_wick(self) -> float:
        return max(min(self.open, self.close) - self.low, 0.0)

    @property
    def body_mid(self) -> float:
        return (self.open + self.close) / 2.0


@dataclass(frozen=True)
class Pivot:
    index: int
    timestamp: datetime
    price: float
    kind: Literal["high", "low"]


@dataclass(frozen=True)
class StructureABCD:
    symbol: str
    direction: Direction
    structure_tf: str
    a: Pivot
    b: Pivot
    c: Pivot
    a_level: float
    atr: float

    @property
    def id_key(self) -> str:
        ts = self.a.timestamp.astimezone(timezone.utc).strftime("%Y%m%d%H%M")
        return f"{self.symbol}|{self.direction}|{self.structure_tf}|{ts}|{self.a_level:.4f}"


@dataclass(frozen=True)
class PatternMatch:
    name: str  # e.g. "Bearish Engulfing", "Inverted Hammer", "Evening Star"
    direction: Direction
    start_index: int
    end_index: int  # Index of the confirmation (last) candle
    candles: tuple[Candle, ...]


@dataclass(frozen=True)
class TradeSignal:
    symbol: str
    display_name: str
    direction: Direction
    structure_tf: str
    entry_tf: str
    pattern_name: str
    structure: StructureABCD
    d_timestamp: datetime
    d_high: float
    d_low: float
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    session: str
    data_source: str
    decimals: int = 2
    partial_tp: float | None = None
    partial_tp_rr: float | None = None
    partial_tp_pct: int = 50
    move_sl_to_be: bool = True
    htf_ema_period: int | None = None
    htf_ema_value: float | None = None
    candles_for_chart: tuple[Candle, ...] = field(default_factory=tuple, repr=False)
    pattern_indices: tuple[int, ...] = field(default_factory=tuple, repr=False)

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop_loss)

    @property
    def reward(self) -> float:
        return abs(self.take_profit - self.entry)

    @property
    def risk_pct(self) -> float:
        return (self.risk / self.entry * 100.0) if self.entry else 0.0

    @property
    def dedup_key(self) -> str:
        d_ts = self.d_timestamp.astimezone(timezone.utc).strftime("%Y%m%d%H%M")
        return f"{self.structure.id_key}|{self.entry_tf}|{self.pattern_name}|{d_ts}"

    @property
    def level_dedup_key(self) -> str:
        """One signal per A-level + direction + entry timeframe so we don't spam point D."""
        return f"{self.structure.id_key}|{self.entry_tf}"
