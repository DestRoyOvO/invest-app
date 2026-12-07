"""Forward returns and the labels built from them.

A signal formed at the close of session k is bought at the adjusted open of k + 1 and sold at the adjusted close of
k + h, as forwardReturn in lib/evaluation.ts: the close the signal was computed from is never a fill price. The label
is the return in excess of the same-day equal-weight mean of the cross-section (a mean of returns; the notebooks this
replaces subtracted the change of an average of price levels), ranked within the date.
"""

from __future__ import annotations

import numpy as np
from scipy import stats as sps

from .data import Panel, on_calendar


def forward_returns(panel: Panel, ks: np.ndarray, h: int) -> np.ndarray:
    """Return per session of `ks` and stock: adjusted open of k + 1 to adjusted close of k + h. NaN when a bar is
    missing or k + h lies beyond the data."""
    ks = np.asarray(ks, dtype=int)
    out = np.full((ks.size, panel.n_stocks), np.nan)
    inside = ks + h < panel.n_sessions
    if h < 1 or not inside.any():
        return out
    entry = panel.adj_open[ks[inside] + 1]
    exit_ = panel.adj_close[ks[inside] + h]
    with np.errstate(divide="ignore", invalid="ignore"):
        r = exit_ / entry - 1
    out[inside] = np.where((entry > 0) & (exit_ > 0), r, np.nan)
    return out


def market_forward_returns(panel: Panel, ks: np.ndarray, h: int) -> np.ndarray:
    """The market's return over the same span: its adjusted open of k + 1 to its adjusted close of k + h."""
    ks = np.asarray(ks, dtype=int)
    out = np.full(ks.size, np.nan)
    inside = ks + h < panel.n_sessions
    if h < 1 or not inside.any():
        return out
    position = np.arange(panel.n_sessions, dtype="int32")
    adj_open = on_calendar(panel.market.adj_open, position)
    adj_close = on_calendar(panel.market.adj_close, position)
    out[inside] = adj_close[ks[inside] + h] / adj_open[ks[inside] + 1] - 1
    return out


def excess_returns(returns: np.ndarray, eligible: np.ndarray, min_stocks: int) -> np.ndarray:
    """Returns minus the same-day mean of the eligible stocks that have one. A session with fewer than `min_stocks`
    such stocks is all NaN, and so is every stock outside the cross-section."""
    out = np.full(returns.shape, np.nan)
    for d in range(returns.shape[0]):
        have = eligible[d] & np.isfinite(returns[d])
        if have.sum() >= min_stocks:
            out[d, have] = returns[d, have] - returns[d, have].mean()
    return out


def rank_labels(excess: np.ndarray) -> np.ndarray:
    """Per session, the mid-ranks of the excess returns mapped to (-0.5, 0.5); NaN where there is no excess return.
    A ranked label keeps one crash or one takeover from dominating a squared-error fit."""
    out = np.full(excess.shape, np.nan)
    for d in range(excess.shape[0]):
        have = np.isfinite(excess[d])
        count = int(have.sum())
        if count > 0:
            out[d, have] = (sps.rankdata(excess[d, have], method="average") - 0.5) / count - 0.5
    return out
