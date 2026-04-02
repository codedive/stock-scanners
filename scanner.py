"""
Daily Stock Scanner v2 — Expert Multi-Factor Scoring Engine

═══════════════════════════════════════════════════════
 SCORING SYSTEM  (realistic top score ~14-16 pts)
═══════════════════════════════════════════════════════
 A. OVERSOLD INDICATORS
    RSI < 30                     → +3  (strongly oversold)
    RSI 30-40                    → +2  (moderately oversold)
    RSI Bullish Divergence [NEW] → +2  (price lower low, RSI higher low)
    Stochastic K&D < 20          → +2  (oversold)
    Stochastic K×D crossover     → +1  (bullish flip)

 B. MOMENTUM REVERSAL
    MACD histogram neg→pos       → +3  (highest quality MACD signal)
    EMA9 crosses above EMA21[NEW]→ +2  (fast momentum flip)
    MACD positive (no cross)     → +1  (momentum trending)

 C. PRICE EXHAUSTION
    Price below lower BB         → +3  (extreme oversold)
    Price in lower 25% of BB     → +1  (near oversold)
    Hammer candle [NEW]          → +1  (rejection of lower prices)
    Bullish Engulfing [NEW]      → +1  (buyers overpowered sellers)

 D. VOLUME CONFIRMATION
    Volume spike on GREEN candle → +2  (institutional buying)
    Volume spike on red candle   → +1  (less conviction)
    OBV rising 5-bar [NEW]       → +1  (accumulation)

 E. TREND HEALTH
    200MA bounce (within 1%)[NEW]→ +1  (key support respected)
    Golden Cross + price > 50MA  → +1  (bull trend context)
    Price BELOW 200MA            → -1  (falling knife penalty)

Grades: ≥12 FIRE | ≥9 STRONG | ≥7 GOOD | <7 WATCH
Default threshold: score ≥ 7
"""

import json
import logging
import os
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional

import pandas as pd

try:
    import yfinance as yf
except ImportError:
    print("ERROR: yfinance not installed.\nRun: pip install -r requirements.txt")
    sys.exit(1)

from indicators import (
    atr, bollinger_bands, bullish_divergence, ema,
    is_bullish_engulfing, is_hammer, macd, obv,
    rsi, sma, stochastic, volume_ratio,
)
from notifier import send_desktop_notification, send_telegram_message

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def _setup_logging(log_file: str = "scanner.log") -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(path: str = "config.json") -> dict:
    if not os.path.exists(path):
        logger.error(f"Config file not found: {path}")
        sys.exit(1)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Single-stock analysis
# ---------------------------------------------------------------------------

def analyze_stock(symbol: str, config: dict) -> Optional[Dict]:
    """
    Download OHLCV data for *symbol*, compute indicators, score buy signals.
    Returns a result dict if score >= 0, or None on data/download error.
    """
    ic = config["indicators"]

    try:
        ticker = yf.Ticker(symbol)
        df = ticker.history(period=config.get("data_period", "1y"), auto_adjust=True)

        if df.empty:
            logger.warning(f"{symbol}: No data returned (possibly delisted).")
            return None

        # Need at least (ma_long + some buffer) rows for reliable signals
        min_rows = ic["ma_long"] + 10
        if len(df) < min_rows:
            logger.warning(f"{symbol}: Only {len(df)} rows (need {min_rows}).")

        close  = df["Close"]
        high   = df["High"]
        low    = df["Low"]
        volume = df["Volume"]
        open_  = df["Open"]

        # --- Compute indicators ---
        rsi_s           = rsi(close, ic["rsi_period"])
        macd_line, sig_line, hist = macd(close, ic["macd_fast"], ic["macd_slow"], ic["macd_signal"])
        bb_upper, bb_mid, bb_lower = bollinger_bands(close, ic["bb_period"], ic["bb_std"])
        ma_short        = sma(close, ic["ma_short"])
        ma_long         = sma(close, ic["ma_long"])
        vol_rat         = volume_ratio(volume, ic["volume_period"])
        stoch_k, stoch_d = stochastic(high, low, close, ic["stoch_k_period"], ic["stoch_d_period"])
        ema_fast        = ema(close, ic.get("ema_fast", 9))
        ema_slow        = ema(close, ic.get("ema_slow", 21))
        atr_s           = atr(high, low, close, ic.get("atr_period", 14))
        obv_s           = obv(close, volume)
        has_divergence  = bullish_divergence(close, rsi_s, ic.get("rsi_divergence_lookback", 20))
        hammer          = is_hammer(open_, high, low, close)
        engulf          = is_bullish_engulfing(open_, close)

        # --- Latest values ---
        def _last(s: pd.Series, n: int = 1):
            return s.iloc[-n] if len(s) >= n else float("nan")

        cur_close     = _last(close)
        prev_close    = _last(close, 2)
        cur_open      = _last(open_)
        cur_rsi       = _last(rsi_s)
        cur_hist      = _last(hist)
        prev_hist     = _last(hist, 2)
        cur_bb_upper  = _last(bb_upper)
        cur_bb_lower  = _last(bb_lower)
        cur_ma_short  = _last(ma_short)
        cur_ma_long   = _last(ma_long)
        cur_vol       = _last(vol_rat)
        cur_stoch_k   = _last(stoch_k)
        cur_stoch_d   = _last(stoch_d)
        prev_stoch_k  = _last(stoch_k, 2)
        prev_stoch_d  = _last(stoch_d, 2)
        cur_ema_fast  = _last(ema_fast)
        prev_ema_fast = _last(ema_fast, 2)
        cur_ema_slow  = _last(ema_slow)
        prev_ema_slow = _last(ema_slow, 2)
        cur_atr       = _last(atr_s)
        obv_slope_up  = (
            len(obv_s) >= 5
            and pd.notna(obv_s.iloc[-1]) and pd.notna(obv_s.iloc[-5])
            and float(obv_s.iloc[-1]) > float(obv_s.iloc[-5])
        )

        price_chg_pct = ((cur_close - prev_close) / prev_close * 100) if prev_close else 0.0

        # ================================================================
        # SCORING ENGINE v2 — Expert Multi-Factor Buy Signal System
        # ================================================================
        score   = 0
        signals: List[str] = []

        # ------------------------------------------------------------------
        # A. OVERSOLD INDICATORS  (max 8 pts)
        # ------------------------------------------------------------------

        # A1. RSI
        if pd.notna(cur_rsi):
            if cur_rsi < ic["rsi_oversold"]:
                score += 3
                signals.append(f"RSI {cur_rsi:.1f} — STRONGLY OVERSOLD (<{ic['rsi_oversold']})")
            elif cur_rsi < ic["rsi_moderate"]:
                score += 2
                signals.append(f"RSI {cur_rsi:.1f} — Oversold (<{ic['rsi_moderate']})")

        # A2. RSI Bullish Divergence — price lower low but RSI higher low
        if has_divergence:
            score += 2
            signals.append("RSI BULLISH DIVERGENCE — price made lower low, RSI made higher low (reversal signal)")

        # A3. Stochastic
        if pd.notna(cur_stoch_k) and pd.notna(cur_stoch_d):
            if cur_stoch_k < ic["stoch_oversold"] and cur_stoch_d < ic["stoch_oversold"]:
                score += 2
                signals.append(f"Stochastic {cur_stoch_k:.1f}/{cur_stoch_d:.1f} — OVERSOLD (<{ic['stoch_oversold']})")
            elif (
                pd.notna(prev_stoch_k) and pd.notna(prev_stoch_d)
                and prev_stoch_k < prev_stoch_d
                and cur_stoch_k > cur_stoch_d
            ):
                score += 1
                signals.append(f"Stochastic — Bullish K×D crossover ({cur_stoch_k:.1f} crossed above D)")

        # ------------------------------------------------------------------
        # B. MOMENTUM REVERSAL  (max 6 pts)
        # ------------------------------------------------------------------

        # B1. MACD histogram crossover
        if pd.notna(cur_hist) and pd.notna(prev_hist):
            if prev_hist < 0 and cur_hist > 0:
                score += 3
                signals.append("MACD — BULLISH CROSSOVER (histogram flipped negative→positive)")
            elif cur_hist > 0:
                score += 1
                signals.append("MACD — Positive momentum")

        # B2. EMA 9/21 crossover — fast momentum flip signal
        if (
            pd.notna(cur_ema_fast) and pd.notna(cur_ema_slow)
            and pd.notna(prev_ema_fast) and pd.notna(prev_ema_slow)
        ):
            if prev_ema_fast <= prev_ema_slow and cur_ema_fast > cur_ema_slow:
                score += 2
                signals.append("EMA 9 CROSSED ABOVE EMA 21 — fast momentum turning bullish")

        # ------------------------------------------------------------------
        # C. PRICE EXHAUSTION — Bollinger Bands & Candle Patterns  (max 5 pts)
        # ------------------------------------------------------------------

        # C1. Bollinger Band position
        if pd.notna(cur_bb_lower) and pd.notna(cur_bb_upper):
            bb_range = cur_bb_upper - cur_bb_lower
            if bb_range > 0:
                if cur_close < cur_bb_lower:
                    score += 3
                    signals.append("BB — Price BELOW lower band — extreme oversold, mean-reversion likely")
                elif cur_close < cur_bb_lower + bb_range * 0.25:
                    score += 1
                    signals.append("BB — Price in lower 25% of Bollinger range")

        # C2. Candle reversal pattern
        if hammer:
            score += 1
            signals.append("HAMMER candle — long lower wick, strong rejection of lower prices")
        elif engulf:
            score += 1
            signals.append("BULLISH ENGULFING candle — buyers fully overpowered sellers")

        # ------------------------------------------------------------------
        # D. VOLUME CONFIRMATION  (max 3 pts)
        # ------------------------------------------------------------------

        # D1. Volume spike — quality filter: green candle = institutional buying
        green_candle = pd.notna(cur_open) and cur_close > cur_open
        if pd.notna(cur_vol) and cur_vol >= ic["volume_spike_multiplier"]:
            if green_candle:
                score += 2
                signals.append(f"Volume spike {cur_vol:.1f}x avg on GREEN candle — institutional buying")
            else:
                score += 1
                signals.append(f"Volume spike {cur_vol:.1f}x avg (caution: on red candle)")

        # D2. OBV accumulation (rising OBV = smart money accumulating)
        if obv_slope_up:
            score += 1
            signals.append("OBV rising — institutional accumulation detected")

        # ------------------------------------------------------------------
        # E. TREND HEALTH  (max +2, penalty −1)
        # ------------------------------------------------------------------

        if pd.notna(cur_ma_long):
            dist_pct = (cur_close - cur_ma_long) / cur_ma_long * 100
            if -1.0 <= dist_pct <= 1.0 and cur_close >= cur_ma_long:
                score += 1
                signals.append("Price bouncing off 200-day MA support (within 1%) — key level held")
            elif cur_close < cur_ma_long:
                score -= 1
                signals.append("⚠ Price BELOW 200-day MA — downtrend context (−1 penalty)")

        if pd.notna(cur_ma_short) and pd.notna(cur_ma_long):
            if cur_ma_short > cur_ma_long and cur_close > cur_ma_short:
                score += 1
                signals.append("Golden Cross active — 50MA > 200MA, price in confirmed bull trend")

        # ------------------------------------------------------------------
        # Grade & ATR-based risk levels
        # ------------------------------------------------------------------
        grade = (
            "FIRE"   if score >= 12 else
            "STRONG" if score >= 9  else
            "GOOD"   if score >= 7  else
            "WATCH"
        )
        stop_loss = round(cur_close - 2 * cur_atr, 4) if pd.notna(cur_atr) else None
        target    = round(cur_close + 3 * cur_atr, 4) if pd.notna(cur_atr) else None

        return {
            "symbol":       symbol,
            "score":        score,
            "grade":        grade,
            "price":        cur_close,
            "change_pct":   price_chg_pct,
            "rsi":          cur_rsi,
            "bb_upper":     cur_bb_upper,
            "bb_lower":     cur_bb_lower,
            "ma_short":     cur_ma_short,
            "ma_long":      cur_ma_long,
            "volume_ratio": cur_vol,
            "stoch_k":      cur_stoch_k,
            "atr":          cur_atr,
            "stop_loss":    stop_loss,
            "target":       target,
            "signals":      signals,
        }

    except Exception as exc:
        logger.error(f"Error analysing {symbol}: {exc}")
        return None


# ---------------------------------------------------------------------------
# Scanner loop
# ---------------------------------------------------------------------------

def run_scanner(config: dict) -> List[Dict]:
    """Analyse every stock in config['stocks']. Returns results above threshold."""
    symbols: List[str] = config.get("stocks", [])
    min_score: int = config.get("min_signal_score", 5)
    results: List[Dict] = []

    logger.info(f"Starting scan of {len(symbols)} stocks (threshold score >= {min_score})…")

    for idx, symbol in enumerate(symbols, 1):
        logger.info(f"[{idx:>3}/{len(symbols)}] {symbol}…")
        result = analyze_stock(symbol, config)

        if result is None:
            continue

        sc = result["score"]
        if sc >= min_score:
            results.append(result)
            logger.info(f"        ✅ BUY SIGNAL  score={sc}  price=${result['price']:.2f}")
        else:
            logger.info(f"        —  score={sc}")

        time.sleep(0.4)   # polite rate-limit for Yahoo Finance

    results.sort(key=lambda r: r["score"], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def _star_rating(score: int) -> str:
    """Visual strength indicator."""
    if score >= 12:
        return "★★★★★"
    if score >= 9:
        return "★★★★☆"
    if score >= 7:
        return "★★★☆☆"
    if score >= 5:
        return "★★☆☆☆"
    return "★☆☆☆☆"


def format_console_report(results: List[Dict], total: int, min_score: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    sep = "=" * 60

    lines = [
        sep,
        f"  DAILY STOCK SCANNER — {now}",
        sep,
    ]

    if not results:
        lines += [
            "",
            f"  No stocks reached the buy-signal threshold (score >= {min_score}).",
            f"  Scanned {total} stocks.",
            "",
        ]
    else:
        lines += ["", f"  TOP BUY SIGNALS — {len(results)} stock(s) found", ""]

        for rank, r in enumerate(results, 1):
            chg = f"+{r['change_pct']:.2f}%" if r["change_pct"] >= 0 else f"{r['change_pct']:.2f}%"
            stars = _star_rating(r["score"])
            lines.append(f"  #{rank}  {r['symbol']:<6}  Score: {r['score']:>2}  {stars}  ${r['price']:.2f} ({chg})")
            lines.append(f"       RSI: {r['rsi']:.1f}  |  Stoch: {r['stoch_k']:.1f}  |  Vol: {r['volume_ratio']:.1f}x avg")
            for sig in r["signals"]:
                lines.append(f"       • {sig}")
            lines.append("")

    lines += [
        sep,
        f"  Scanned: {total} stocks | Signals: {len(results)} | Min score: {min_score}",
        sep,
    ]
    return "\n".join(lines)


def format_telegram_report(results: List[Dict], total: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    if not results:
        return (
            f"📊 *Daily Stock Scanner — {now}*\n\n"
            f"No buy signals found today.\nScanned {total} stocks."
        )

    lines = [
        f"📈 *DAILY STOCK SCANNER — {now}*",
        f"🎯 *{len(results)} Buy Signal(s) Found!*",
        "",
    ]

    for rank, r in enumerate(results[:10], 1):   # Telegram: cap at 10
        chg = f"+{r['change_pct']:.2f}%" if r["change_pct"] >= 0 else f"{r['change_pct']:.2f}%"
        fire = "🔥" if r["score"] >= 10 else ("🚀" if r["score"] >= 7 else "📊")
        lines.append(f"{fire} *{rank}. {r['symbol']}* | Score: {r['score']} | ${r['price']:.2f} ({chg})")
        lines.append(f"   RSI: {r['rsi']:.1f} | Vol: {r['volume_ratio']:.1f}x")
        for sig in r["signals"][:3]:     # max 3 signals per stock to keep it readable
            lines.append(f"   • {sig}")
        lines.append("")

    if len(results) > 10:
        lines.append(f"_…and {len(results) - 10} more signal(s)._\n")

    lines.append(f"_Scanned {total} stocks total._")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def save_results(report: str, results: List[Dict], folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")

    txt_path = os.path.join(folder, f"scan_{stamp}.txt")
    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(report)
    logger.info(f"Report saved → {txt_path}")

    if results:
        csv_path = os.path.join(folder, f"signals_{stamp}.csv")
        pd.DataFrame([
            {
                "Symbol":    r["symbol"],
                "Score":     r["score"],
                "Price":     round(r["price"], 4),
                "Change%":   round(r["change_pct"], 2),
                "RSI":       round(r["rsi"], 2),
                "Stoch_K":   round(r["stoch_k"], 2),
                "Vol_Ratio": round(r["volume_ratio"], 2),
                "Signals":   " | ".join(r["signals"]),
            }
            for r in results
        ]).to_csv(csv_path, index=False)
        logger.info(f"CSV saved      → {csv_path}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    _setup_logging()
    logger.info("=" * 60)
    logger.info("  DAILY STOCK SCANNER STARTING")
    logger.info("=" * 60)

    config = load_config()
    symbols = config.get("stocks", [])

    results = run_scanner(config)

    report = format_console_report(results, len(symbols), config.get("min_signal_score", 5))
    print("\n" + report)

    if config.get("save_results", True):
        save_results(report, results, config.get("results_folder", "results"))

    # ---- Desktop notification ----
    if config.get("desktop_notification", True):
        if results:
            top = ", ".join(r["symbol"] for r in results[:5])
            send_desktop_notification(
                title=f"Stock Scanner — {len(results)} Buy Signal(s)!",
                message=f"Top picks: {top}\nCheck the console / results folder for details.",
            )
        else:
            send_desktop_notification(
                title="Stock Scanner — Scan Complete",
                message=f"Scanned {len(symbols)} stocks. No strong buy signals today.",
            )

    # ---- Telegram notification ----
    tg = config.get("telegram", {})
    if tg.get("enabled") and tg.get("bot_token") != "YOUR_BOT_TOKEN_HERE":
        tg_msg = format_telegram_report(results, len(symbols))
        send_telegram_message(tg["bot_token"], tg["chat_id"], tg_msg)

    logger.info("Scan complete!")


if __name__ == "__main__":
    main()
