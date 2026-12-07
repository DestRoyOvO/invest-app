"""Point-in-time features of a stock at chosen sessions, and their cross-sectional transforms.

Every feature is a pure number (a ratio, a return, a correlation), so a cross-section compares like with like: the
notebooks this replaces fed raw MACD, the slope of a moving average in dollars and cumulative on-balance volume to
the model, which mostly rank stocks by their price level and their listing date.

A value at session index i uses the stock's own bars up to and including i, never later ones (tested by perturbing the
future). The five style factors (12-1 momentum, 1-month return, 52-week high, 63-session volatility, 252-session beta)
follow lib/factors.ts to the letter, so the app shows the same numbers the model reads; a fixture shared with the
TypeScript tests keeps the two implementations equal.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass

import numpy as np
from scipy import signal
from scipy import stats as sps

from .data import Bars, Panel, align

TRADING_DAYS = 252
#: Sessions a stock needs up to and including a date for every feature to exist (its index must be at least 252).
MIN_HISTORY = 253
#: Beta needs at least this share of the window's sessions to match the market's (lib/factors.ts).
BETA_MIN_OVERLAP = 0.8


@dataclass(frozen=True)
class Feature:
    name: str
    description: str


FEATURES: tuple[Feature, ...] = (
    Feature("mom_12_1", "12-1 month momentum: the close 21 sessions ago over the close 252 sessions ago, minus 1"),
    Feature("rev_1m", "1-month return: the close over the close 21 sessions ago, minus 1"),
    Feature("mom_6_1", "6-1 month momentum: the close 21 sessions ago over the close 126 sessions ago, minus 1"),
    Feature("mom_3m", "3-month return: the close over the close 63 sessions ago, minus 1"),
    Feature("rev_1w", "1-week return: the close over the close 5 sessions ago, minus 1"),
    Feature("high52", "52-week high: the close over the highest close of the last 252 sessions"),
    Feature("vol_63", "Annualized standard deviation of the last 63 daily returns"),
    Feature("vol_252", "Annualized standard deviation of the last 252 daily returns"),
    Feature("vol_ratio", "Volatility regime: standard deviation of the last 21 daily returns over that of the last 252"),
    Feature("beta_252", "Beta of the last 252 daily returns to SPY on matching sessions"),
    Feature("idio_vol_252", "Annualized standard deviation of the residuals of that regression"),
    Feature("downside_ratio_126", "Root mean square of the negative daily returns over that of the positive ones, 126 sessions"),
    Feature("maxdd_252", "Deepest peak-to-trough fall of the close within the last 252 sessions"),
    Feature("ma_gap_50", "Close over its 50-session average, minus 1"),
    Feature("ma_gap_200", "Close over its 200-session average, minus 1"),
    Feature("ma200_slope", "The 200-session average over its value 21 sessions earlier, minus 1"),
    Feature("macd_norm", "MACD(12, 26) divided by the close"),
    Feature("macd_hist_norm", "MACD histogram (MACD minus its 9-session average) divided by the close"),
    Feature("rsi_14", "Wilder's RSI over 14 sessions"),
    Feature("mfi_14", "Money flow index over 14 sessions, from the typical price and volume"),
    Feature("volume_trend", "Median volume of the last 21 sessions over the median of the last 126"),
    Feature("up_volume_share_63", "Share of the last 63 sessions' volume traded on days the close rose"),
    Feature("amihud_63", "Log of the mean absolute daily return per dollar traded, 63 sessions (Amihud illiquidity)"),
    Feature("dollar_volume_63", "Log of the mean dollar volume of the last 63 sessions"),
    Feature("trend_sr_126", "Mean over standard deviation of the last 126 daily returns"),
    Feature("trend_sr_252", "Mean over standard deviation of the last 252 daily returns"),
    Feature("max_ret_21", "Largest daily return of the last 21 sessions"),
    Feature("skew_126", "Skewness of the last 126 daily returns"),
    Feature("wavelet_noise_128", "Share of the last 128 daily log returns' energy in the finest Haar wavelet detail"),
)
FEATURE_NAMES: tuple[str, ...] = tuple(feature.name for feature in FEATURES)
FEATURE_INDEX: dict[str, int] = {name: i for i, name in enumerate(FEATURE_NAMES)}

#: The five style factors of lib/factors.ts and the side the literature expects to outperform.
STYLE_FACTORS: dict[str, int] = {"mom_12_1": 1, "rev_1m": -1, "high52": 1, "vol_63": -1, "beta_252": -1}


def _windows(values: np.ndarray, at: np.ndarray, width: int, first: int = 0) -> np.ndarray:
    """Rows of the `width` values ending at each index of `at`, NaN for a row that would start before `first`."""
    start = at - width + 1
    ok = start >= first
    idx = np.clip(start, 0, None)[:, None] + np.arange(width)[None, :]
    out = values[idx].astype(float)
    out[~ok] = np.nan
    return out


def ema(values: np.ndarray, span: int) -> np.ndarray:
    """Exponential moving average seeded with the first value: e[k] = a * x[k] + (1 - a) * e[k - 1], a = 2 / (span + 1)."""
    if values.size == 0:
        return values.astype(float)
    a = 2.0 / (span + 1)
    out, _ = signal.lfilter([a], [1.0, -(1.0 - a)], values, zi=[(1.0 - a) * values[0]])
    return out


def wilder_rsi(prices: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder's RSI: the average gain and loss are seeded with the simple mean of the first `period` changes and then
    smoothed as (avg * (period - 1) + current) / period. 100 without losses, 50 when the price did not move at all
    (as lib/signal.ts). NaN before `period` changes exist."""
    n = prices.size
    out = np.full(n, np.nan)
    if n <= period:
        return out
    change = np.diff(prices)
    gain = np.clip(change, 0, None)
    loss = np.clip(-change, 0, None)
    a = 1.0 / period

    def smooth(x: np.ndarray) -> np.ndarray:
        seed = x[:period].mean()
        rest, _ = signal.lfilter([a], [1.0, -(1.0 - a)], x[period:], zi=[(1.0 - a) * seed])
        return np.concatenate(([seed], rest))

    g = smooth(gain)
    l = smooth(loss)
    with np.errstate(divide="ignore", invalid="ignore"):
        rsi = 100.0 - 100.0 / (1.0 + g / l)
    rsi = np.where(l > 0, rsi, np.where(g > 0, 100.0, 50.0))
    out[period:] = rsi
    return out


def market_returns_on(bars: Bars, market: Bars) -> np.ndarray:
    """The market's daily return on each of the stock's sessions, NaN where the two calendars do not line up: both the
    session and the stock's previous one must be consecutive market sessions (alignBenchmarkReturns in lib/factors.ts)."""
    j = align(market, bars.dates).astype(int)
    out = np.full(bars.dates.size, np.nan)
    if j.size < 2:
        return out
    cur = j[1:]
    prev = j[:-1]
    ok = (cur >= 1) & (prev >= 0) & (cur == prev + 1)
    out[1:][ok] = market.adj_close[cur[ok]] / market.adj_close[prev[ok]] - 1
    return out


def stock_features(bars: Bars, market_returns: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Raw feature values, shape (len(at), len(FEATURES)), at the stock's own session indices `at` (each at least
    MIN_HISTORY - 1). A feature its inputs cannot support is NaN."""
    p = bars.adj_close
    n = p.size
    at = np.asarray(at, dtype=int)
    out = np.full((at.size, len(FEATURES)), np.nan)
    if at.size == 0:
        return out
    if at.min() < MIN_HISTORY - 1 or at.max() >= n:
        raise ValueError("stock_features needs indices between MIN_HISTORY - 1 and the last bar.")

    def put(name: str, values: np.ndarray) -> None:
        out[:, FEATURE_INDEX[name]] = np.where(np.isfinite(values), values, np.nan)

    r = np.full(n, np.nan)
    r[1:] = p[1:] / p[:-1] - 1
    now = p[at]

    with np.errstate(divide="ignore", invalid="ignore"):
        put("mom_12_1", p[at - 21] / p[at - 252] - 1)
        put("rev_1m", now / p[at - 21] - 1)
        put("mom_6_1", p[at - 21] / p[at - 126] - 1)
        put("mom_3m", now / p[at - 63] - 1)
        put("rev_1w", now / p[at - 5] - 1)

        p252 = _windows(p, at, 252)
        put("high52", now / p252.max(axis=1))
        put("maxdd_252", (p252 / np.maximum.accumulate(p252, axis=1) - 1).min(axis=1))

        r21 = _windows(r, at, 21, first=1)
        r63 = _windows(r, at, 63, first=1)
        r126 = _windows(r, at, 126, first=1)
        r252 = _windows(r, at, 252, first=1)
        sd21 = r21.std(axis=1, ddof=1)
        sd63 = r63.std(axis=1, ddof=1)
        sd126 = r126.std(axis=1, ddof=1)
        sd252 = r252.std(axis=1, ddof=1)
        put("vol_63", sd63 * math.sqrt(TRADING_DAYS))
        put("vol_252", sd252 * math.sqrt(TRADING_DAYS))
        put("vol_ratio", sd21 / sd252)
        put("trend_sr_126", r126.mean(axis=1) / sd126)
        put("trend_sr_252", r252.mean(axis=1) / sd252)
        put("max_ret_21", r21.max(axis=1))
        put("skew_126", sps.skew(r126, axis=1, bias=True))
        down = np.sqrt((np.minimum(r126, 0) ** 2).mean(axis=1))
        up = np.sqrt((np.maximum(r126, 0) ** 2).mean(axis=1))
        put("downside_ratio_126", np.where(up > 0, down / up, np.nan))

        # Beta and residual volatility on the sessions the stock and the market share.
        m252 = _windows(market_returns, at, 252, first=1)
        both = np.isfinite(r252) & np.isfinite(m252)
        count = both.sum(axis=1)
        x = np.where(both, r252, 0.0)
        y = np.where(both, m252, 0.0)
        safe = np.maximum(count, 1)
        mx = x.sum(axis=1) / safe
        my = y.sum(axis=1) / safe
        dx = np.where(both, r252 - mx[:, None], 0.0)
        dy = np.where(both, m252 - my[:, None], 0.0)
        var_y = (dy * dy).sum(axis=1)
        enough = (count >= BETA_MIN_OVERLAP * 252) & (var_y > 1e-18)
        beta = np.where(enough, (dx * dy).sum(axis=1) / np.where(var_y > 0, var_y, 1.0), np.nan)
        residual = dx - beta[:, None] * dy
        idio = np.sqrt((residual * residual).sum(axis=1) / np.maximum(count - 2, 1)) * math.sqrt(TRADING_DAYS)
        put("beta_252", beta)
        put("idio_vol_252", np.where(enough, idio, np.nan))

        ma50 = _windows(p, at, 50).mean(axis=1)
        ma200 = _windows(p, at, 200).mean(axis=1)
        ma200_before = _windows(p, at - 21, 200).mean(axis=1)
        put("ma_gap_50", now / ma50 - 1)
        put("ma_gap_200", now / ma200 - 1)
        put("ma200_slope", ma200 / ma200_before - 1)

        macd = ema(p, 12) - ema(p, 26)
        put("macd_norm", macd[at] / now)
        put("macd_hist_norm", (macd - ema(macd, 9))[at] / now)
        put("rsi_14", wilder_rsi(p)[at])

        # Money flow index from the typical price; a day without volume carries no flow.
        typical = (bars.high + bars.low + bars.close) / 3
        flow = typical * bars.volume
        direction = np.zeros(n)
        direction[1:] = np.sign(np.diff(typical))
        pos_flow = _windows(np.where(direction > 0, flow, 0.0), at, 14, first=1)
        neg_flow = _windows(np.where(direction < 0, flow, 0.0), at, 14, first=1)
        valid14 = np.isfinite(_windows(flow, at, 14, first=1)).sum(axis=1)
        pos_sum = np.nansum(pos_flow, axis=1)
        neg_sum = np.nansum(neg_flow, axis=1)
        mfi = np.where(neg_sum > 0, 100.0 - 100.0 / (1.0 + pos_sum / np.where(neg_sum > 0, neg_sum, 1.0)), np.where(pos_sum > 0, 100.0, 50.0))
        put("mfi_14", np.where(valid14 >= 10, mfi, np.nan))

        v21 = _windows(bars.volume, at, 21)
        v63 = _windows(bars.volume, at, 63, first=1)
        v126 = _windows(bars.volume, at, 126)
        ok21 = np.isfinite(v21).sum(axis=1) >= 15
        ok63 = np.isfinite(v63).sum(axis=1) >= 50
        ok126 = np.isfinite(v126).sum(axis=1) >= 100
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN windows are handled by the count checks
            put("volume_trend", np.where(ok21 & ok126, np.nanmedian(v21, axis=1) / np.nanmedian(v126, axis=1), np.nan))
            total = np.nansum(v63, axis=1)
            rising = np.nansum(np.where(r63 > 0, v63, 0.0), axis=1)
            put("up_volume_share_63", np.where(ok63 & (total > 0), rising / np.where(total > 0, total, 1.0), np.nan))
            dollars = _windows(bars.close * bars.volume, at, 63, first=1)
            impact = np.where(dollars > 0, np.abs(r63) / dollars, np.nan)
            put("amihud_63", np.where(ok63, np.log(np.nanmean(impact, axis=1)), np.nan))
            put("dollar_volume_63", np.where(ok63, np.log(np.nanmean(dollars, axis=1)), np.nan))

        # Haar wavelet, finest level: detail d_j = (x_2j - x_2j+1) / sqrt(2). Its share of the energy is high when
        # consecutive returns keep flipping (noise) and low when they persist.
        log_r = np.full(n, np.nan)
        log_r[1:] = np.log(p[1:] / p[:-1])
        w = _windows(log_r, at, 128, first=1)
        detail = (w[:, 0::2] - w[:, 1::2]) / math.sqrt(2)
        energy = (w * w).sum(axis=1)
        put("wavelet_noise_128", np.where(energy > 0, (detail * detail).sum(axis=1) / np.where(energy > 0, energy, 1.0), np.nan))
    return out


def compute_features(panel: Panel, ks: np.ndarray) -> np.ndarray:
    """Raw features at the calendar sessions `ks`, shape (len(ks), stocks, features). NaN where a stock has no bar on
    the session or fewer than MIN_HISTORY sessions up to it."""
    ks = np.asarray(ks, dtype=int)
    out = np.full((ks.size, panel.n_stocks, len(FEATURES)), np.nan)
    for i, bars in enumerate(panel.bars):
        own = panel.pos[ks, i].astype(int)
        ready = own >= MIN_HISTORY - 1
        if not ready.any():
            continue
        out[ready, i, :] = stock_features(bars, market_returns_on(bars, panel.market), own[ready])
    return out


def eligibility(
    panel: Panel,
    ks: np.ndarray,
    raw: np.ndarray,
    *,
    universe: str,
    exclude: list[str],
    min_price: float,
) -> np.ndarray:
    """Which stocks form the cross-section at each session, shape (len(ks), stocks).

    A stock needs a bar on the session, MIN_HISTORY sessions up to it, the five style factors, a close of at least
    `min_price` as it traded that day, and must not be an excluded second share class. In the "members" universe it
    must also have joined the index on or before the session; "listed" drops that condition (every constituent of
    today's list that traded).

    The price floor reads the close with the listed splits undone (Panel.raw_close), not the split-adjusted one:
    Yahoo's close is divided by every later split, so a floor on it would drop a stock years before a split nobody
    could have known about (NVDA until 2016), and keep one that traded under a dollar before a later reverse split.
    Where Yahoo scaled a history for an event it lists no split for, that close is still off by the event's factor;
    check_integrity lists those symbols with their lowest such close.
    """
    if universe not in ("members", "listed"):
        raise ValueError(f"Unknown universe {universe!r}.")
    ks = np.asarray(ks, dtype=int)
    ready = panel.pos[ks] >= MIN_HISTORY - 1
    style = np.isfinite(raw[:, :, [FEATURE_INDEX[name] for name in STYLE_FACTORS]]).all(axis=2)
    traded = np.nan_to_num(panel.raw_close[ks], nan=0.0)
    served = np.nan_to_num(panel.close[ks], nan=0.0)
    # Yahoo serves the split-adjusted close rounded to six decimals in single precision, and the split factor
    # multiplies that rounding: a close of exactly 1.00 before a 3-for-1 split comes back as 0.999999. The slack is
    # twice that error, far below a cent, so a tie with the floor does not turn on which splits came later.
    factor = np.divide(traded, served, out=np.ones_like(traded), where=served > 0)
    priced = traded + 1e-6 * np.maximum(factor, 1.0) + 1e-7 * traded >= min_price
    allowed = ~np.isin(np.array(panel.symbols), exclude)
    out = ready & style & priced & allowed[None, :]
    if universe == "members":
        out &= panel.date_added[None, :] <= panel.dates[ks][:, None]
    return out


def rank_transform(raw: np.ndarray, eligible: np.ndarray) -> np.ndarray:
    """Per session and feature, the eligible stocks' mid-ranks mapped to (-0.5, 0.5): (rank - 0.5) / n - 0.5.

    An eligible stock without a value gets 0, the middle of the cross-section; stocks outside it get NaN. Ranks make
    every feature comparable across dates and immune to outliers, and they are what the models are trained on.
    """
    out = np.full(raw.shape, np.nan)
    for d in range(raw.shape[0]):
        members = np.flatnonzero(eligible[d])
        if members.size == 0:
            continue
        block = raw[d, members, :]
        ranked = np.zeros(block.shape)
        for f in range(block.shape[1]):
            have = np.isfinite(block[:, f])
            count = int(have.sum())
            if count > 0:
                ranked[have, f] = (sps.rankdata(block[have, f], method="average") - 0.5) / count - 0.5
        out[d, members, :] = ranked
    return out


def composite_score(raw: np.ndarray, eligible: np.ndarray) -> np.ndarray:
    """The no-fit baseline: the equal-weight mean of the five style factors' cross-sectional z-scores, each in its
    literature direction (the "Composite" of lib/research.ts). NaN outside the cross-section."""
    out = np.full(raw.shape[:2], np.nan)
    for d in range(raw.shape[0]):
        members = np.flatnonzero(eligible[d])
        if members.size < 3:
            continue
        total = np.zeros(members.size)
        for name, direction in STYLE_FACTORS.items():
            values = direction * raw[d, members, FEATURE_INDEX[name]]
            sd = values.std(ddof=1)
            if not sd > 0:
                total[:] = np.nan
                break
            total += (values - values.mean()) / sd
        out[d, members] = total / len(STYLE_FACTORS)
    return out
