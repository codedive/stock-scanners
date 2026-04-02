# Daily Stock Scanner

Scans a configurable list of stocks every morning and sends **buy signals** to your Windows desktop and/or Telegram.

---

## Buy Signal Scoring

Each stock is scored out of ~16 points using multiple technical indicators:

| Signal | Points | Meaning |
|---|---|---|
| RSI < 30 | +3 | Strongly oversold |
| RSI 30–40 | +2 | Moderately oversold |
| MACD bullish crossover | +3 | Histogram flipped negative→positive |
| MACD positive (no cross) | +1 | Positive momentum |
| Price below lower Bollinger Band | +3 | Oversold by volatility measure |
| Price in lower 25% of BB range | +1 | Near lower band |
| Golden Cross active (50MA > 200MA) | +2 | Bull trend |
| Recent Golden Cross (< 10 sessions) | +1 | Fresh trend change |
| Price above 50-day MA | +1 | Short-term trend support |
| Volume spike (> 1.5× avg) | +1 | Institutional buying conviction |
| Stochastic K & D both < 20 | +2 | Oversold momentum |
| Stochastic bullish K×D crossover | +1 | Momentum reversal |

**Default threshold: score ≥ 5** — configurable in `config.json`.

---

## Quick Start

### 1. Install Python
Download from https://www.python.org (3.10 or newer). During install, tick **"Add Python to PATH"**.

### 2. Install dependencies
Double-click **`install.bat`** — or run:
```
pip install -r requirements.txt
```

### 3. Configure stocks
Edit **`config.json`** — replace the `"stocks"` list with your preferred tickers:
```json
"stocks": ["AAPL", "MSFT", "NVDA", "TSLA"]
```
> US stocks use plain symbols (AAPL).  
> Other markets: append the exchange suffix (e.g. `"COMI.CA"` for Egyptian EGX, `"HSBA.L"` for London).

### 4. Run the scanner
Double-click **`run_scanner.bat`**.

---

## Telegram Setup (optional but recommended)

1. Open Telegram → search **@BotFather** → send `/newbot`
2. Follow the prompts and copy the **bot token**
3. Open your new bot and press **Start**
4. Run the setup wizard:
   ```
   python setup_telegram.py
   ```
5. The wizard will auto-detect your `chat_id` and send a test message.

---

## Schedule to Run Automatically at 9:00 AM

### Windows Task Scheduler (recommended)

1. Press `Win + S` → search **"Task Scheduler"** → Open it
2. Click **Create Basic Task…**
3. **Name:** `Daily Stock Scanner`
4. **Trigger:** Daily → Start: `9:00:00 AM`
5. **Action:** Start a Program
   - **Program:** `python`
   - **Arguments:** `scanner.py`
   - **Start in:** `E:\work\Stock\DailyScanner`
6. Click Finish

> **Tip:** To run even if you're not logged in, open the task → Properties → tick *"Run whether user is logged on or not"* and enter your Windows password.

---

## Configuration Reference (`config.json`)

```json
{
    "stocks": ["AAPL", "MSFT", ...],        // Ticker symbols to scan
    "telegram": {
        "enabled": false,                    // true after running setup_telegram.py
        "bot_token": "...",
        "chat_id": "..."
    },
    "desktop_notification": true,            // Windows toast notification
    "min_signal_score": 5,                   // Minimum score to include in results
    "data_period": "1y",                     // yfinance period: 1mo 3mo 6mo 1y 2y
    "save_results": true,                    // Save txt + CSV in results/ folder
    "results_folder": "results",
    "indicators": {
        "rsi_period": 14,
        "rsi_oversold": 30,                  // RSI below this = oversold (+3 pts)
        "rsi_moderate": 40,                  // RSI below this = moderate (+2 pts)
        "macd_fast": 12,
        "macd_slow": 26,
        "macd_signal": 9,
        "bb_period": 20,
        "bb_std": 2.0,
        "ma_short": 50,                      // Short moving average (Golden Cross)
        "ma_long": 200,                      // Long moving average (Golden Cross)
        "volume_period": 20,                 // Baseline period for avg volume
        "volume_spike_multiplier": 1.5,      // e.g. 1.5 = 50% above average
        "stoch_k_period": 14,
        "stoch_d_period": 3,
        "stoch_oversold": 20
    }
}
```

---

## Output

### Console / Log file (`scanner.log`)
```
============================================================
  DAILY STOCK SCANNER — 2026-04-02 09:00
============================================================

  TOP BUY SIGNALS — 3 stock(s) found

  #1  NVDA    Score: 12  ★★★★★  $875.50 (+2.31%)
       RSI: 28.4  |  Stoch: 18.2  |  Vol: 2.1x avg
       • RSI 28.4 — STRONGLY OVERSOLD (<30)
       • MACD — BULLISH CROSSOVER (histogram flipped positive)
       • BB — Price BELOW lower band ($851.20) — oversold
       • Volume spike — 2.1x average

  #2  AMD     Score:  8  ★★★★☆  $162.10 (-0.85%)
       ...
```

### Results folder (`results/`)
- `scan_2026-04-02_09-00.txt` — full text report
- `signals_2026-04-02_09-00.csv` — spreadsheet of signals

---

## File Structure

```
DailyScanner/
├── scanner.py          ← Main scanner (run this)
├── indicators.py       ← RSI, MACD, BB, MA, Stochastic, Volume
├── notifier.py         ← Desktop & Telegram notifications
├── config.json         ← Your settings & stock list
├── setup_telegram.py   ← One-time Telegram setup wizard
├── requirements.txt    ← Python dependencies
├── install.bat         ← Install dependencies (run once)
├── run_scanner.bat     ← Launch scanner (double-click)
├── scanner.log         ← Running log file (auto-created)
└── results/            ← Historical scan reports (auto-created)
```
