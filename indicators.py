"""
Technical Analysis Indicators
Calculates: RSI, MACD, Bollinger Bands, EMA, SMA, ATR, OBV,
            Volume Ratio, Stochastic, Divergence, Candle Patterns
"""

import pandas as pd
import numpy as np
from typing import Tuple


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index — values below 30 = oversold (buy zone)"""
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(window=period, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).rolling(window=period, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """
    Moving Average Convergence Divergence.
    Returns: (macd_line, signal_line, histogram)
    Histogram crossing from negative to positive = bullish signal.
    """
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def bollinger_bands(
    close: pd.Series,
    period: int = 20,
    std_dev: float = 2.0,
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """
    Bollinger Bands (upper, middle, lower).
    Price below lower band = oversold, potential reversal buy.
    """
    middle = close.rolling(window=period, min_periods=period).mean()
    std = close.rolling(window=period, min_periods=period).std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    return upper, middle, lower


def sma(close: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average"""
    return close.rolling(window=period, min_periods=period).mean()


def volume_ratio(volume: pd.Series, period: int = 20) -> pd.Series:
    """Current volume as a multiple of the N-day average volume"""
    avg = volume.rolling(window=period, min_periods=period).mean()
    return volume / avg.replace(0, np.nan)


def stochastic(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    k_period: int = 14,
    d_period: int = 3,
) -> Tuple[pd.Series, pd.Series]:
    """
    Stochastic Oscillator (%K, %D).
    Both below 20 = oversold. %K crossing above %D = bullish signal.
    """
    lowest_low = low.rolling(window=k_period, min_periods=k_period).min()
    highest_high = high.rolling(window=k_period, min_periods=k_period).max()
    denom = (highest_high - lowest_low).replace(0, np.nan)
    k = 100 * (close - lowest_low) / denom
    d = k.rolling(window=d_period, min_periods=d_period).mean()
    return k, d


# ---------------------------------------------------------------------------
# NEW — Expert-level indicators added in v2
# ---------------------------------------------------------------------------

def ema(close: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average — more weight on recent prices than SMA."""
    return close.ewm(span=period, adjust=False).mean()


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """
    Average True Range — measures volatility.
    Used to size stop-losses: stop = entry − 2×ATR (standard practice).
    """
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """
    On-Balance Volume — cumulative directional volume.
    Rising OBV while price is flat/falling = institutional accumulation (bullish).
    """
    direction = close.diff().apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    return (direction * volume).cumsum()


def bullish_divergence(
    close: pd.Series,
    rsi_series: pd.Series,
    lookback: int = 20,
) -> bool:
    """
    Bullish RSI Divergence: price makes a LOWER low, but RSI makes a HIGHER low.
    This divergence is one of the most reliable early reversal signals in TA.
    Requires at least (lookback + 2) bars of data.
    """
    if len(close) < lookback + 2 or len(rsi_series) < lookback + 2:
        return False

    half = lookback // 2
    price_slice = close.iloc[-lookback:].values
    rsi_slice   = rsi_series.iloc[-lookback:].values

    price_first  = price_slice[:half]
    price_second = price_slice[half:]
    rsi_first    = rsi_slice[:half]
    rsi_second   = rsi_slice[half:]

    if len(price_first) == 0 or len(price_second) == 0:
        return False

    idx1 = int(np.argmin(price_first))
    idx2 = int(np.argmin(price_second))

    p1, p2 = float(price_first[idx1]),  float(price_second[idx2])
    r1, r2 = float(rsi_first[idx1]),    float(rsi_second[idx2])

    if any(np.isnan(v) for v in (p1, p2, r1, r2)):
        return False

    # Price LOWER low (at least 1% lower) AND RSI HIGHER low (at least 1.5 pts higher)
    return (p2 < p1 * 0.99) and (r2 > r1 + 1.5)


def is_hammer(
    open_p: pd.Series,
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
) -> bool:
    """
    Hammer candle at the current bar:
      - Lower shadow ≥ 2× the body
      - Upper shadow ≤ 50% of the body
      - Bullish close (close ≥ open)
    Signals rejection of lower prices — strong potential reversal at support.
    """
    o = float(open_p.iloc[-1])
    h = float(high.iloc[-1])
    l = float(low.iloc[-1])
    c = float(close.iloc[-1])
    body = abs(c - o)
    full = h - l
    if body == 0 or full == 0:
        return False
    lower_wick = min(o, c) - l
    upper_wick = h - max(o, c)
    return (lower_wick >= 2 * body) and (upper_wick <= body * 0.5) and (c >= o)


def is_bullish_engulfing(open_p: pd.Series, close: pd.Series) -> bool:
    """
    Bullish Engulfing pattern (two-bar):
      - Previous candle: bearish (close < open)
      - Current candle:  bullish (close > open), body fully engulfs prior body
    One of the strongest candlestick reversal signals.
    """
    if len(open_p) < 2 or len(close) < 2:
        return False
    prev_o = float(open_p.iloc[-2])
    prev_c = float(close.iloc[-2])
    curr_o = float(open_p.iloc[-1])
    curr_c = float(close.iloc[-1])
    return bool(
        (prev_c < prev_o) and       # previous bearish
        (curr_c > curr_o) and       # current bullish
        (curr_o <= prev_c) and      # opens at or below prev close
        (curr_c >= prev_o)          # closes at or above prev open
    )
