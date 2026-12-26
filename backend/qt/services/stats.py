"""Per-symbol statistics derived from daily bars.

Pure functions over bar lists (oldest-first) so they're testable without a
broker. The point of these numbers is to make a strategy's settings
judgeable *before* you commit to them — above all ATR%, which tells you
whether a stop is wider than the symbol's ordinary daily noise.
"""

from datetime import datetime, timedelta, timezone


def _ts(bar: dict) -> datetime:
    return datetime.fromisoformat(bar["t"].replace("Z", "+00:00"))


def pct_change_over(bars: list[dict], days: int, current_price: float | None = None) -> float | None:
    """% change from the close ~`days` calendar days ago to `current_price`
    (or the last close). None if history doesn't reach back that far."""
    if not bars:
        return None
    price_now = current_price if current_price is not None else float(bars[-1]["c"])
    cutoff = _ts(bars[-1]) - timedelta(days=days)
    older = [b for b in bars if _ts(b) <= cutoff]
    if not older:
        return None  # don't silently compare against a shorter window
    base = float(older[-1]["c"])
    if not base:
        return None
    return round((price_now / base - 1) * 100, 2)


def atr_pct(bars: list[dict], period: int = 14, current_price: float | None = None) -> float | None:
    """Average True Range as a % of price — the symbol's typical daily move.

    True Range accounts for overnight gaps, not just the day's high-low:
    max(high-low, |high-prevClose|, |low-prevClose|).
    """
    if len(bars) < period + 1:
        return None
    trs = []
    for prev, cur in zip(bars[-(period + 1) : -1], bars[-period:]):
        high, low = float(cur["h"]), float(cur["l"])
        prev_close = float(prev["c"])
        trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    atr = sum(trs) / len(trs)
    price = current_price if current_price is not None else float(bars[-1]["c"])
    if not price:
        return None
    return round(atr / price * 100, 2)


def sma(bars: list[dict], period: int) -> float | None:
    if len(bars) < period:
        return None
    return sum(float(b["c"]) for b in bars[-period:]) / period


def vs_sma_pct(bars: list[dict], period: int = 200, current_price: float | None = None) -> float | None:
    """% above (+) or below (−) the N-day moving average — the same trend
    test the regime filter applies to SPY, per symbol."""
    average = sma(bars, period)
    if not average:
        return None
    price = current_price if current_price is not None else float(bars[-1]["c"])
    return round((price / average - 1) * 100, 2)


def rsi_from_closes(closes: list[float], period: int = 14) -> float | None:
    """Wilder's Relative Strength Index (0–100) over a list of closes, oldest
    first. >70 is conventionally "overbought", <30 "oversold". Needs at least
    `period`+1 closes, else None. Uses Wilder's smoothing: a simple average of the
    first `period` gains/losses, then an exponential-style running average.

    This is the pure core — the live engine and the backtester both call it so
    RSI can't drift between them (mirrors how MACD is shared)."""
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0  # no losses = maxed; flat = neutral
    rs = avg_gain / avg_loss
    return round(100 - 100 / (1 + rs), 1)


# How many completed bars back the RSI *direction* rules look. Three sessions,
# matching MACD_SLOPE_SPAN: long enough that one noisy close doesn't flip the
# verdict, short enough to still describe "this week". It is what makes both
# "crossed up through 30" and "RSI is falling" answerable from two numbers
# instead of a whole series.
RSI_SLOPE_SPAN = 3


def rsi_back(
    bars: list[dict], period: int = 14, span: int = RSI_SLOPE_SPAN
) -> float | None:
    """RSI as it stood `span` completed bars ago, or None without the history.

    Paired with `rsi`, this is the whole basis of the direction rules:
        rising      = rsi > rsi_back
        crossed up  = rsi_back <= threshold < rsi
    A LEVEL says how far a move has gone; these two together say which way it is
    going, which is a different question and usually the more useful one."""
    if span <= 0 or len(bars) <= span:
        return None
    return rsi(bars[:-span], period)


def rsi(bars: list[dict], period: int = 14, current_price: float | None = None) -> float | None:
    """RSI over daily bars. `current_price` (the live quote), when given, replaces
    the last close so the watchlist reading is up to date intraday. The engine's
    signal path passes only COMPLETED daily bars and no current_price, so it gets
    a stable daily RSI that doesn't wiggle with each intraday tick (like MACD)."""
    if len(bars) < period + 1:
        return None
    closes = [float(b["c"]) for b in bars]
    if current_price is not None:
        closes[-1] = current_price
    return rsi_from_closes(closes, period)


def _ema_series(values: list[float], period: int) -> list[float | None]:
    """EMA over `values` (oldest-first), seeded with the SMA of the first
    `period` points. Returns a list aligned to `values`; entries before the seed
    are None."""
    if period <= 0 or len(values) < period:
        return [None] * len(values)
    k = 2 / (period + 1)
    out: list[float | None] = [None] * len(values)
    prev = sum(values[:period]) / period  # SMA seed
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def _macd_lines(
    closes: list[float], fast: int, slow: int, signal: int
) -> tuple[list[float], list[float]] | None:
    """(macd_line, signal_line) oldest-first, trimmed to where BOTH are defined.

    The one implementation. `macd` reads its last point; the ranking metrics read
    the whole series to measure how the histogram is MOVING. A second copy of
    this EMA chain that drifted from this one would put the ranker and the entry
    signal on subtly different MACDs — the exact class of bug the shared
    rsi_from_closes core exists to prevent."""
    if not (0 < fast < slow) or signal <= 0 or len(closes) < slow + signal:
        return None
    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)
    macd_line = [
        (f - s) for f, s in zip(ema_fast, ema_slow) if f is not None and s is not None
    ]
    if len(macd_line) < signal:
        return None
    signal_series = _ema_series(macd_line, signal)
    pairs = [(l, s) for l, s in zip(macd_line, signal_series) if s is not None]
    if not pairs:
        return None
    return [l for l, _ in pairs], [s for _, s in pairs]


def macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[float, float, float] | None:
    """MACD (line, signal, histogram) at the LAST close.

    `closes` is oldest-first and must contain only COMPLETED bars — the caller
    excludes any in-progress bar, so there is NO look-ahead. MACD line =
    EMA(fast) − EMA(slow); signal = EMA(signal) of the MACD line; histogram =
    line − signal. Returns None when there isn't enough history to form the
    signal line (needs ≥ slow + signal points; more to stabilise the EMAs)."""
    lines = _macd_lines(closes, fast, slow, signal)
    if lines is None:
        return None
    last_line, last_sig = lines[0][-1], lines[1][-1]
    return round(last_line, 6), round(last_sig, 6), round(last_line - last_sig, 6)


# How many completed daily bars back macd_slope_pct measures the histogram's
# change over. Three sessions: long enough that one noisy close doesn't decide
# the ranking, short enough to still be describing "this week".
MACD_SLOPE_SPAN = 3


def _macd_hist_pct(
    bars: list[dict], fast: int, slow: int, signal: int
) -> tuple[list[float], float] | None:
    """(histogram series, price) for the ranking metrics, or None.

    Price is the LAST CLOSE in `bars`, not a live quote — deliberately. MACD
    itself is computed from completed bars only (see `macd`) precisely so the
    signal doesn't wiggle with every intraday tick, and a metric that held the
    indicator still while its divisor moved would reorder the pool on nothing.
    It also makes both metrics pure functions of completed daily bars, so the
    replay and the live engine cannot disagree about them."""
    closes = [float(b["c"]) for b in bars]
    lines = _macd_lines(closes, fast, slow, signal)
    if lines is None or not closes or not closes[-1]:
        return None
    return [l - s for l, s in zip(*lines)], closes[-1]


def macd_strength_pct(
    bars: list[dict], fast: int = 12, slow: int = 26, signal: int = 9
) -> float | None:
    """The MACD histogram as a % OF PRICE — how far the fast average has pulled
    ahead of its signal, relative to what the share costs.

    Dividing by price is what makes this rankable ACROSS symbols at all. Raw
    MACD scales with the share price: measured on Werner's pool, DELL's histogram
    read +13.44 while AAL's read +0.029 on the same day, purely because DELL is a
    $400 stock and AAL a $14 one. Ranking the raw number would sort the list by
    price and call it momentum.

    Higher = stronger current up-momentum. Note this is a LEVEL, and the
    histogram peaks late in a move — see macd_slope_pct for the leading version."""
    got = _macd_hist_pct(bars, fast, slow, signal)
    if got is None:
        return None
    hist, price = got
    return round(hist[-1] / price * 100, 4)


def macd_slope_pct(
    bars: list[dict], fast: int = 12, slow: int = 26, signal: int = 9,
    span: int = MACD_SLOPE_SPAN,
) -> float | None:
    """How fast the MACD histogram is RISING, as a % of price over `span` bars.

    The leading counterpart to macd_strength_pct. A histogram LEVEL is highest
    when a move is furthest along — rank by it and you buy what has already run,
    which is the same failure mode as ranking by RSI. The histogram's rate of
    change turns positive as momentum builds, so this ranks a name that is
    accelerating above one that is merely high and flattening.

    Positive = momentum building; negative = fading, even while still bullish."""
    got = _macd_hist_pct(bars, fast, slow, signal)
    if got is None:
        return None
    hist, price = got
    if span <= 0 or len(hist) < span + 1:
        return None
    return round((hist[-1] - hist[-1 - span]) / price * 100, 4)


def macd_bullish(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> bool | None:
    """True when the MACD line is above its signal line (momentum bullish),
    False when at/below, None when there isn't enough history to decide."""
    m = macd(closes, fast, slow, signal)
    if m is None:
        return None
    return m[0] > m[1]


# TREND VOTE. Six moving averages each cast one vote: is the last completed daily
# close above me? Buy on 4 or more, sell on 2 or fewer, and 3 changes nothing —
# that gap is what stops a price hovering at its average from trading every day.
#
# FIXED ON PURPOSE, like the RSI period. Measured on BTC + ETH 2021-2026, every
# average from 30 to 80 days worked about equally well, and which single one was
# best changed from year to year. Voting takes the whole range instead of betting
# on one, and a knob here would only invite re-tuning on the same history.
TREND_LOOKBACKS = (30, 40, 50, 60, 70, 80)
TREND_ENTER_VOTES = 4
TREND_EXIT_VOTES = 2


def trend_votes(closes: list[float]) -> int | None:
    """How many of the TREND_LOOKBACKS averages the last close is above (0-6).
    None until there is enough history for the LONGEST one: a partial count would
    read as a weak trend when it is really a short history."""
    if len(closes) < max(TREND_LOOKBACKS):
        return None
    last = closes[-1]
    return sum(1 for n in TREND_LOOKBACKS if last > sum(closes[-n:]) / n)


def compute(bars: list[dict], current_price: float | None = None) -> dict:
    """All watchlist stats for one symbol. Missing history yields None rather
    than a number computed over a shorter window than advertised."""
    return {
        "change_30d_pct": pct_change_over(bars, 30, current_price),
        "atr_pct": atr_pct(bars, 14, current_price),
        "vs_sma200_pct": vs_sma_pct(bars, 200, current_price),
        "rsi": rsi(bars, 14, current_price),
        "bars_available": len(bars),
    }


def utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
