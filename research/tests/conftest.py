"""Synthetic bars and panels for the tests: seeded random walks, so every run sees the same data."""

from __future__ import annotations

import numpy as np
import pytest

from mlrank.data import Bars, Constituent, Panel, assemble_panel

SECTORS = ("technology", "healthcare", "financials", "energy")


def sessions(n: int, start: str = "2000-01-03") -> np.ndarray:
    return np.busday_offset(np.datetime64(start, "D"), np.arange(n), roll="forward")


def make_bars(symbol: str, dates: np.ndarray, rng: np.random.Generator, *, drift: np.ndarray | float = 0.0003, vol: float = 0.02, price: float = 50.0) -> Bars:
    """A random walk with gaps between close and next open, a dividend-like adjustment and lognormal volume."""
    n = dates.size
    close = price * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    open_ = np.empty(n)
    open_[0] = price
    open_[1:] = close[:-1] * np.exp(rng.normal(0, 0.004, n - 1))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    # Adjusted closes sit below raw closes in the past, as after dividends.
    adj = close * 0.9998 ** np.arange(n - 1, -1, -1)
    volume = np.round(rng.lognormal(14, 0.4, n))
    return Bars(symbol, dates, open_, high, low, close, adj, volume)


def make_panel(n_stocks: int = 40, n_sessions: int = 900, seed: int = 7, *, momentum: float = 0.0, late: int = 0) -> Panel:
    """A panel of random walks around a common market factor.

    `momentum` plants a predictable pattern: each stock's drift flips between plus and minus that value in long
    regimes, so past returns say something about the next ones. `late` stocks list halfway through.
    """
    rng = np.random.default_rng(seed)
    dates = sessions(n_sessions)
    market_r = rng.normal(0.0003, 0.01, n_sessions)
    market_close = 100 * np.exp(np.cumsum(market_r))
    market_open = np.concatenate(([100.0], market_close[:-1]))
    market = Bars("SPY", dates, market_open, np.maximum(market_open, market_close), np.minimum(market_open, market_close), market_close, market_close.copy(), np.full(n_sessions, 1e8))
    constituents = []
    bars = {}
    for i in range(n_stocks):
        symbol = f"S{i:03d}"
        first = n_sessions // 2 if i < late else 0
        drift: np.ndarray | float = 0.0002
        if momentum:
            regime = np.sign(rng.normal(size=n_sessions // 200 + 2))
            drift = momentum * np.repeat(regime, 200)[rng.integers(0, 200) :][: n_sessions - first]
        own = dates[first:]
        beta = 0.5 + rng.random()
        base = make_bars(symbol, own, rng, drift=drift, vol=0.015 + 0.02 * rng.random(), price=20 + 80 * rng.random())
        # Add the market's move so betas differ across stocks.
        factor = np.exp(np.cumsum(beta * market_r[first:]))
        bars[symbol] = Bars(symbol, own, base.open * factor, base.high * factor, base.low * factor, base.close * factor, base.adj_close * factor, base.volume)
        constituents.append(Constituent(symbol, f"Company {i}", SECTORS[i % len(SECTORS)], np.datetime64("1990-01-01", "D")))
    return assemble_panel(constituents, bars, market=market, extra={"RSP": market, "QQQ": market}, data_from=str(dates[0]))


@pytest.fixture(scope="session")
def panel() -> Panel:
    return make_panel()


@pytest.fixture(scope="session")
def momentum_panel() -> Panel:
    return make_panel(n_stocks=80, n_sessions=2600, seed=11, momentum=0.0012)
