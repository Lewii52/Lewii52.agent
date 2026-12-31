from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from .models import Candle, TradeSignal
from .strategy import detect_abcd_structures, evaluate_entry_signals


@dataclass
class BacktestSummary:
    symbol: str
    entry_tf: str
    data_source: str
    total_signals: int
    wins: int
    losses: int
    open_trades: int
    win_rate_pct: float
    net_r: float
    signals: list[TradeSignal]


def simulate_signal_outcome(signal: TradeSignal, future_candles: Sequence[Candle]) -> str:
    """
    Walk forward bar-by-bar after entry. Conservative rule: if both SL and TP
    hit inside the same candle, count it as a loss (SL first).
    """
    for c in future_candles:
        if signal.direction == "bearish":
            if c.high >= signal.stop_loss:
                return "loss"
            if c.low <= signal.take_profit:
                return "win"
        else:
            if c.low <= signal.stop_loss:
                return "loss"
            if c.high >= signal.take_profit:
                return "win"
    return "open"


def run_backtest_for_series(
    symbol: str,
    display_name: str,
    structure_tf: str,
    structure_candles: Sequence[Candle],
    entry_tf: str,
    entry_candles: Sequence[Candle],
    data_source: str,
    strategy_cfg: dict[str, Any],
    patterns_cfg: dict[str, Any],
    decimals: int = 2,
) -> BacktestSummary:
    """Replay ABCD Break & Retest over historical bars without look-ahead bias."""
    seen_levels: set[str] = set()
    signals: list[TradeSignal] = []
    wins = losses = open_trades = 0
    rr = float(strategy_cfg.get("risk_reward", 5.0))

    s_ptr = 0
    for e_idx in range(25, len(entry_candles)):
        e_ts = entry_candles[e_idx].timestamp
        while s_ptr < len(structure_candles) and structure_candles[s_ptr].timestamp <= e_ts:
            s_ptr += 1
        if s_ptr < 20:
            continue

        structs = detect_abcd_structures(
            symbol=symbol,
            structure_candles=structure_candles[:s_ptr],
            structure_tf=structure_tf,
            strategy_cfg=strategy_cfg,
        )
        if not structs:
            continue

        found = evaluate_entry_signals(
            symbol=symbol,
            display_name=display_name,
            entry_tf=entry_tf,
            entry_candles=entry_candles[: e_idx + 1],
            structures=structs,
            data_source=data_source,
            strategy_cfg=strategy_cfg,
            patterns_cfg=patterns_cfg,
            decimals=decimals,
            check_indices=[e_idx],
        )
        for sig in found:
            if sig.level_dedup_key in seen_levels:
                continue
            seen_levels.add(sig.level_dedup_key)
            signals.append(sig)
            outcome = simulate_signal_outcome(sig, entry_candles[e_idx + 1 :])
            if outcome == "win":
                wins += 1
            elif outcome == "loss":
                losses += 1
            else:
                open_trades += 1

    closed = wins + losses
    win_rate = (wins / closed * 100.0) if closed else 0.0
    net_r = wins * rr - losses * 1.0
    return BacktestSummary(
        symbol=symbol,
        entry_tf=entry_tf,
        data_source=data_source,
        total_signals=len(signals),
        wins=wins,
        losses=losses,
        open_trades=open_trades,
        win_rate_pct=win_rate,
        net_r=net_r,
        signals=signals,
    )
