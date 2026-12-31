from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .backtest import run_backtest_for_series
from .charts import render_signal_chart
from .config import get_telegram_credentials, load_config
from .data_fetcher import fetch_with_fallback
from .models import TradeSignal
from .notifier import format_signal_message, send_telegram_signal, send_telegram_text
from .state import SignalState
from .strategy import detect_abcd_structures, evaluate_entry_signals

logger = logging.getLogger("abcd_agent")


def scan_once(
    cfg: dict[str, Any],
    dry_run: bool = False,
    save_charts_dir: str | None = None,
) -> list[TradeSignal]:
    symbols_cfg = [s for s in cfg.get("symbols", []) if s.get("enabled", True)]
    tf_cfg = cfg.get("timeframes", {})
    structure_tfs = list(tf_cfg.get("structure", ["15m"]))
    entry_tfs = list(tf_cfg.get("entry", ["5m", "3m"]))
    strategy_cfg = cfg.get("strategy", {})
    patterns_cfg = cfg.get("patterns", {})
    notif_cfg = cfg.get("notifications", {})
    state_cfg = cfg.get("state", {})

    state = SignalState(
        path=state_cfg.get("path", "data/state.json"),
        ttl_hours=int(notif_cfg.get("dedup_ttl_hours", 72)),
    )
    now_utc = datetime.now(timezone.utc)
    bot_token, chat_id = ("", "")
    if not dry_run:
        bot_token, chat_id = get_telegram_credentials()

    all_new_signals: list[TradeSignal] = []
    max_per_run = int(notif_cfg.get("max_signals_per_run", 10))

    for sym_cfg in symbols_cfg:
        sym_id = sym_cfg["id"]
        display_name = sym_cfg.get("display_name", sym_id)
        providers = sym_cfg.get("providers", [])
        decimals = int(sym_cfg.get("decimals", 2))

        cache: dict[str, tuple[list[Any], str]] = {}
        needed_tfs = list(dict.fromkeys(structure_tfs + entry_tfs))

        for tf in needed_tfs:
            try:
                candles, source = fetch_with_fallback(providers, tf, min_bars=30, now_utc=now_utc)
                cache[tf] = (candles, source)
                logger.info(
                    "[%s] %s: %d closed bars via %s (last=%s close=%.*f)",
                    sym_id,
                    tf,
                    len(candles),
                    source,
                    candles[-1].timestamp.strftime("%Y-%m-%d %H:%M"),
                    decimals,
                    candles[-1].close,
                )
            except Exception as exc:
                logger.error("[%s] Failed to fetch %s data: %s", sym_id, tf, exc)

        # Detect active A-B-C structures across configured structure timeframes
        active_structures = []
        for s_tf in structure_tfs:
            if s_tf not in cache:
                continue
            s_candles, _ = cache[s_tf]
            structs = detect_abcd_structures(
                symbol=sym_id,
                structure_candles=s_candles,
                structure_tf=s_tf,
                strategy_cfg=strategy_cfg,
            )
            logger.info("[%s] %s: %d active A-B-C structure(s)", sym_id, s_tf, len(structs))
            for st in structs:
                logger.debug(
                    "  %s A=%.2f B=%.2f C=%.2f",
                    st.direction,
                    st.a_level,
                    st.b.price,
                    st.c.price,
                )
            active_structures.extend(structs)

        if not active_structures:
            continue

        # Check point D confirmation patterns on 5m and 3m
        for e_tf in entry_tfs:
            if e_tf not in cache:
                continue
            e_candles, e_source = cache[e_tf]
            signals = evaluate_entry_signals(
                symbol=sym_id,
                display_name=display_name,
                entry_tf=e_tf,
                entry_candles=e_candles,
                structures=active_structures,
                data_source=e_source,
                strategy_cfg=strategy_cfg,
                patterns_cfg=patterns_cfg,
                decimals=decimals,
            )
            for sig in signals:
                if state.has(sig.level_dedup_key) or state.has(sig.dedup_key):
                    logger.info("Skipping duplicate signal: %s", sig.level_dedup_key)
                    continue
                if len(all_new_signals) >= max_per_run:
                    logger.warning("Reached max_signals_per_run=%d", max_per_run)
                    break

                all_new_signals.append(sig)
                if save_charts_dir:
                    out = Path(save_charts_dir) / f"{sig.symbol}_{sig.entry_tf}_{sig.direction}_{sig.d_timestamp.strftime('%Y%m%d%H%M')}.png"
                    render_signal_chart(sig, output_path=out)
                    logger.info("Saved chart image to %s", out)

                if dry_run:
                    print("\n" + "=" * 64)
                    print(format_signal_message(
                        sig,
                        secondary_tz_label=str(notif_cfg.get("secondary_tz_label", "EAT")),
                        secondary_tz_offset_hours=int(notif_cfg.get("secondary_tz_offset_hours", 3)),
                    ))
                    print("=" * 64 + "\n")
                else:
                    if not bot_token or not chat_id:
                        raise RuntimeError(
                            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set (or run with --dry-run)."
                        )
                    send_telegram_signal(
                        bot_token=bot_token,
                        chat_id=chat_id,
                        signal=sig,
                        send_chart=bool(notif_cfg.get("send_chart", True)),
                        notif_cfg=notif_cfg,
                    )
                    logger.info("Sent Telegram alert: %s %s %s", sig.symbol, sig.direction, sig.pattern_name)
                    state.mark(sig.level_dedup_key, now_utc=now_utc)
                    state.mark(sig.dedup_key, now_utc=now_utc)

    if not dry_run:
        state.save(now_utc=now_utc)
    logger.info("Scan complete. %d new signal(s) found.", len(all_new_signals))
    return all_new_signals


def run_backtest(cfg: dict[str, Any], save_charts_dir: str | None = None) -> None:
    symbols_cfg = [s for s in cfg.get("symbols", []) if s.get("enabled", True)]
    tf_cfg = cfg.get("timeframes", {})
    structure_tf = list(tf_cfg.get("structure", ["15m"]))[0]
    entry_tfs = list(tf_cfg.get("entry", ["5m", "3m"]))
    strategy_cfg = cfg.get("strategy", {})
    patterns_cfg = cfg.get("patterns", {})
    now_utc = datetime.now(timezone.utc)

    print(f"Running free historical dry-run backtest (structure={structure_tf}, entry={entry_tfs}, RR=1:{strategy_cfg.get('risk_reward', 5.0):g})\n")
    for sym_cfg in symbols_cfg:
        sym_id = sym_cfg["id"]
        display_name = sym_cfg.get("display_name", sym_id)
        providers = sym_cfg.get("providers", [])
        decimals = int(sym_cfg.get("decimals", 2))

        try:
            s_candles, s_src = fetch_with_fallback(providers, structure_tf, min_bars=30, now_utc=now_utc)
        except Exception as exc:
            print(f"[{sym_id}] SKIP structure ({structure_tf}): {exc}")
            continue

        for e_tf in entry_tfs:
            try:
                e_candles, e_src = fetch_with_fallback(providers, e_tf, min_bars=30, now_utc=now_utc)
            except Exception as exc:
                print(f"[{sym_id}] SKIP entry ({e_tf}): {exc}")
                continue
            summary = run_backtest_for_series(
                symbol=sym_id,
                display_name=display_name,
                structure_tf=structure_tf,
                structure_candles=s_candles,
                entry_tf=e_tf,
                entry_candles=e_candles,
                data_source=e_src,
                strategy_cfg=strategy_cfg,
                patterns_cfg=patterns_cfg,
                decimals=decimals,
            )
            print(
                f"[{sym_id:6s} | {e_tf}] bars={len(e_candles):4d} | src={e_src} | "
                f"signals={summary.total_signals} (W={summary.wins}, L={summary.losses}, open={summary.open_trades}) | "
                f"WR={summary.win_rate_pct:.1f}% | net={summary.net_r:+.1f}R"
            )
            if save_charts_dir and summary.signals:
                sig = summary.signals[-1]
                out = Path(save_charts_dir) / f"bt_{sig.symbol}_{sig.entry_tf}_{sig.direction}.png"
                render_signal_chart(sig, output_path=out)
                print(f"  -> sample chart saved: {out}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ABCD Break & Retest Telegram Trading Signal Agent")
    p.add_argument("--config", default=None, help="Path to config.yaml")
    p.add_argument("--dry-run", action="store_true", help="Scan live markets and print signals without sending to Telegram")
    p.add_argument("--once", action="store_true", help="Run a single scan cycle (default for GitHub Actions)")
    p.add_argument("--loop", action="store_true", help="Continuously scan every loop_interval_seconds")
    p.add_argument("--backtest", action="store_true", help="Replay strategy over recent free OHLCV history")
    p.add_argument("--test-telegram", action="store_true", help="Send a quick connectivity test message to Telegram")
    p.add_argument("--save-charts", default=None, help="Optional directory to save generated PNG charts")
    p.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    cfg = load_config(args.config)

    if args.test_telegram:
        token, chat_id = get_telegram_credentials()
        ok = send_telegram_text(
            token,
            chat_id,
            "✅ <b>ABCD Signal Agent connected!</b>\nMonitoring XAUUSD, BTCUSD, and NASDAQ on 5m & 3m (1:5 RR, all sessions).",
        )
        print("Telegram test message sent." if ok else "Telegram returned ok=false.")
        return 0 if ok else 1

    if args.backtest:
        run_backtest(cfg, save_charts_dir=args.save_charts)
        return 0

    if args.loop:
        interval = int(cfg.get("notifications", {}).get("loop_interval_seconds", 180))
        logger.info("Starting continuous loop (interval=%ds)...", interval)
        while True:
            try:
                scan_once(cfg, dry_run=args.dry_run, save_charts_dir=args.save_charts)
            except Exception as exc:
                logger.exception("Error during scan cycle: %s", exc)
            time.sleep(interval)

    scan_once(cfg, dry_run=args.dry_run, save_charts_dir=args.save_charts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
