# ABCD Break & Retest Telegram Signal Agent (100% Free Stack)

Automated trading signal scanner built with **100% free tools** (GitHub Actions + free keyless market data APIs + Telegram Bot API + matplotlib) that detects **ABCD Break & Retest** setups across **XAUUSD (Gold)**, **BTCUSD (Bitcoin)**, and **NASDAQ (`NQ=F` / `QQQ` / `^NDX`)** on **all sessions**, and sends annotated chart alerts straight to Telegram.

---

## Strategy Rules Implemented

### Structure Map (default: `15m` — configurable)
- **Bearish Setup** *(matching your screenshots)*
  1. **A**: Confirmed swing low (key horizontal level).
  2. **B**: Swing high above **A**.
  3. **C**: Break of Structure (BOS) below **A** (with candle close confirmation below **A**).
  4. **D**: Pullback retesting level **A** from below (wick slightly above **A** allowed).
- **Bullish Setup** *(exact reverse)*
  1. **A**: Confirmed swing high (key horizontal level).
  2. **B**: Swing low below **A**.
  3. **C**: Break of Structure (BOS) above **A** (with candle close confirmation above **A**).
  4. **D**: Pullback retesting level **A** from above (wick slightly below **A** allowed).

### Point D Entry Triggers (`5m` & `3m` — closed candles only)
- **Bullish patterns**: `Bullish Engulfing`, `Hammer`, `Morning Star`
- **Bearish patterns**: `Bearish Engulfing`, `Inverted Hammer`, `Evening Star`

### Risk Management (exact rules)
- **Entry**: Close of the confirmation pattern candle (= open of the new candle right after).
- **Stop Loss (SL)**:
  - **Bearish**: High of the last (confirmation) candle.
  - **Bullish**: Low of the last (confirmation) candle.
- **Take Profit (TP)**: **1:5 Risk-to-Reward** (`risk_reward: 5.0` in [config.yaml](config.yaml)).
- **Sessions**: **All sessions** enabled (Asia, London, New York, London/NY Overlap, Weekend 24/7 Crypto). The active session is shown in every alert for reference.

---

## 100% Free Tools & Data Sources

| Component | Free Tool | API Key? |
|---|---|---|
| Hosting & Scheduler | GitHub + GitHub Actions (`schedule` every 5 min) | No |
| Alerts | Telegram Bot API (`@BotFather`) | Free Bot Token |
| BTCUSD Data | Coinbase Exchange API → Kraken fallback → Yahoo fallback | No |
| XAUUSD Data | Yahoo `GC=F` → Kraken `XAUTUSD` (spot gold proxy) → Coinbase `PAXG-USD` | No |
| NASDAQ Data | Yahoo `NQ=F` → Yahoo `QQQ` (extended hours proxy) → Yahoo `^NDX` | No |
| `3m` Timeframe | Resampled locally from live `1m` OHLCV bars | — |
| Chart Images | `matplotlib` (TradingView-style ABCD + 1:5 RR PNG) | No |

> **Why no Binance?** Binance's public API returns `HTTP 451` (geo-blocked) on US GitHub Actions runners. Coinbase and Kraken public APIs work globally with zero API keys.
>
> **About XAUUSD & NASDAQ proxies:** When Yahoo intraday futures bars (`GC=F` / `NQ=F`) are empty/closed, the agent automatically falls back to **Kraken `XAUTUSD`** / **Coinbase `PAXG-USD`** (1:1 physical gold spot tokens, 24/7) and **Yahoo `QQQ`** (extended-hours Nasdaq-100 ETF proxy), and explicitly labels the exact data feed on every Telegram message and chart. Check the exact price on your broker chart before placing orders.

---

## 5-Minute Free Setup Guide (GitHub + Telegram)

### 1. Create a free Telegram Bot
1. Open Telegram, message **`@BotFather`**, send `/newbot`, and follow the prompts to get your **`TELEGRAM_BOT_TOKEN`**.
2. Start a chat with your new bot (or add it to your private Telegram channel/group and make it an admin).
3. Get your **`TELEGRAM_CHAT_ID`**:
   - Open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser after sending a message to the bot (or channel), and copy `"chat":{"id": ...}`.

### 2. Push this folder to a GitHub repository
1. Create a new repository on GitHub (public repos get **unlimited free** GitHub Actions minutes; private repos get 2,000 free minutes/month).
2. Push this project:
   ```bash
   git remote add origin https://github.com/<your-username>/<your-repo>.git
   git push -u origin main
   ```

### 3. Add GitHub Secrets
In your GitHub repo go to **Settings → Secrets and variables → Actions → New repository secret** and add:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

### 4. Enable Workflow Write Permission
In **Settings → Actions → General → Workflow permissions**, ensure **Read and write permissions** is allowed (the workflow also declares `permissions: contents: write`) so it can persist `data/state.json` and never send duplicate alerts.

### 5. Test & Run
Go to **Actions → ABCD Signal Bot → Run workflow**:
- First try `dry_run: true` to inspect logs without sending a message.
- Then run with `dry_run: false` — scheduled runs will fire automatically every 5 minutes!

> **Note on GitHub Actions Cron Timing:** Free GitHub Actions `schedule` cron can occasionally lag by 5–15 minutes under peak load. If you want sharper 3m/5m candle-close timing (still 100% free), either:
> - Use free **[cron-job.org](https://cron-job.org)** to POST to GitHub's `repository_dispatch` endpoint (`event_type: run-scanner`), OR
> - Run locally / on a free-tier VM with `python -m src.main --loop`.

---

## Local CLI Usage

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. Run unit tests
pytest -v

# 2. Dry-run live scan (no Telegram credentials needed)
python -m src.main --once --dry-run

# 3. Historical dry-run backtest & save sample PNG charts
python -m src.main --backtest --save-charts ./charts_out

# 4. Test Telegram connectivity (after copying .env.example -> .env)
cp .env.example .env
python -m src.main --test-telegram

# 5. Run continuously every 3 minutes locally
python -m src.main --loop
```

---

## Project Layout

```text
.
├── .github/workflows/
│   ├── signal-bot.yml     # Scheduled scanner + dedup state commit
│   └── ci.yml             # Automated pytest checks
├── data/state.json        # Deduplication memory (auto-updated)
├── src/
│   ├── config.py          # YAML + .env loader
│   ├── models.py          # Candle, Pivot, StructureABCD, TradeSignal
│   ├── data_fetcher.py    # Free Coinbase, Kraken, Yahoo fetchers + 1m→3m resampler
│   ├── patterns.py        # Engulfing, Hammer/Inverted Hammer, Morning/Evening Star
│   ├── strategy.py        # ABCD structure + Point D entry + SL + 1:5 TP
│   ├── charts.py          # TradingView-style matplotlib chart renderer
│   ├── notifier.py        # Telegram Bot API sendPhoto/sendMessage
│   ├── state.py           # JSON dedup store with TTL pruning
│   ├── backtest.py        # Conservative no-lookahead simulator
│   └── main.py            # CLI entrypoint
├── tests/                 # Unit tests for all modules
├── config.yaml            # Tune symbols, timeframes, patterns, RR, tolerances
└── requirements.txt
```

> **Disclaimer:** This software is for educational and signal-alerting purposes only — not financial advice. Always verify levels against your broker's exact chart and spread, especially when using proxy feeds, and test thoroughly before risking real capital.
