"""A diversified basket built from a ranking, marked to market every session.

The rank IC says whether a ranking orders stocks; this says what holding its top would have been like. The basket is
deliberately wide (tens of names, a cap per sector): the notebooks this replaces held five stocks, where luck swamps
any ranking. Trades happen at the adjusted open of the session after the signal, costs are charged on what changes
hands, and the comparison is the same universe held in equal weights with the same rebalance dates and no costs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from .data import Panel
from .evaluate import fund_on_calendar
from .stats import moving_block_bootstrap, percentile_interval, t_test

TRADING_DAYS = 252


def pick(pred: np.ndarray, eligible: np.ndarray, sectors: np.ndarray, size: int, max_per_sector: int) -> np.ndarray:
    """The `size` highest predictions of the cross-section, at most `max_per_sector` from one sector; ties by index."""
    candidates = np.flatnonzero(eligible & np.isfinite(pred))
    order = candidates[np.argsort(-pred[candidates], kind="stable")]
    chosen: list[int] = []
    per_sector: dict[str, int] = {}
    for i in order:
        sector = str(sectors[i])
        if per_sector.get(sector, 0) >= max_per_sector:
            continue
        chosen.append(int(i))
        per_sector[sector] = per_sector.get(sector, 0) + 1
        if len(chosen) == size:
            break
    return np.array(chosen, dtype=int)


@dataclass
class Path:
    sessions: np.ndarray  # calendar sessions of the marks (closes)
    equity: np.ndarray  # equity at each mark, starting from 1 before the first trade
    period_returns: np.ndarray  # net return of each holding period, open to open
    turnovers: np.ndarray  # share of names replaced at each rebalance (1 at the first)
    holdings: list[np.ndarray]


def run_basket(panel: Panel, sessions: np.ndarray, select: Callable[[int], np.ndarray], cost: float) -> Path:
    """Holds select(j) from the adjusted open after rebalance session j to the adjusted open after the next one.

    `sessions` are the calendar sessions of the rebalance signals; the last one only closes the final period. Names
    are held in equal weights at entry and drift until the next rebalance. A missing mark carries the previous one.
    """
    marks_k: list[np.ndarray] = []
    marks_v: list[np.ndarray] = []
    period_returns: list[float] = []
    turnovers: list[float] = []
    holdings: list[np.ndarray] = []
    equity = 1.0
    previous: set[int] = set()
    for j in range(len(sessions) - 1):
        k, k_next = int(sessions[j]), int(sessions[j + 1])
        names = select(j)
        entry = panel.adj_open[k + 1, names]
        names = names[np.isfinite(entry) & (entry > 0)]
        if names.size == 0:
            raise ValueError(f"No tradable names at session {k}.")
        entry = panel.adj_open[k + 1, names]
        closes = panel.adj_close[k + 1 : k_next + 1, names] / entry
        # Carry the last mark over a missing bar (1 when the first is missing).
        closes = np.where(np.isfinite(closes), closes, np.nan)
        for row in range(closes.shape[0]):
            gap = ~np.isfinite(closes[row])
            if gap.any():
                closes[row, gap] = 1.0 if row == 0 else closes[row - 1, gap]
        out = panel.adj_open[k_next + 1, names] / entry if k_next + 1 < panel.n_sessions else closes[-1]
        out = np.where(np.isfinite(out), out, closes[-1])
        replaced = 1.0 if j == 0 else sum(1 for name in names if int(name) not in previous) / names.size
        charge = cost * replaced * (1.0 if j == 0 else 2.0)
        base = equity * (1 - charge)
        marks_k.append(np.arange(k + 1, k_next + 1))
        marks_v.append(base * closes.mean(axis=1))
        equity_after = base * float(out.mean())
        period_returns.append(equity_after / equity - 1)
        turnovers.append(replaced)
        holdings.append(names)
        equity = equity_after
        previous = {int(name) for name in names}
    return Path(np.concatenate(marks_k), np.concatenate(marks_v), np.array(period_returns), np.array(turnovers), holdings)


def path_stats(equity: np.ndarray) -> dict[str, Any]:
    """Annualized return and volatility and the deepest drawdown of an equity curve that starts from 1."""
    curve = np.concatenate(([1.0], equity))
    daily = curve[1:] / curve[:-1] - 1
    years = daily.size / TRADING_DAYS
    return {
        "annualReturn": float(curve[-1] ** (1 / years) - 1) if years > 0 else None,
        "volatility": float(daily.std(ddof=1) * np.sqrt(TRADING_DAYS)) if daily.size > 1 else None,
        "maxDrawdown": float((curve / np.maximum.accumulate(curve) - 1).min()),
    }


def basket_study(
    panel: Panel,
    grid_k: np.ndarray,
    eligible: np.ndarray,
    pred: np.ndarray,
    rebalances: np.ndarray,
    *,
    size: int,
    max_per_sector: int,
    cost: float,
    market: str,
    equal_weight: str,
    bootstrap: dict[str, int],
    step_sessions: int,
) -> dict[str, Any]:
    """The basket against its own universe in equal weights and against the two index funds, over the holding
    periods between the rebalance grid indices `rebalances` (the last index only ends the final period)."""
    sessions = grid_k[rebalances]
    basket = run_basket(panel, sessions, lambda j: pick(pred[rebalances[j]], eligible[rebalances[j]], panel.sectors, size, max_per_sector), cost)
    universe = run_basket(panel, sessions, lambda j: np.flatnonzero(eligible[rebalances[j]]), 0.0)
    excess = basket.period_returns - universe.period_returns
    test = t_test(excess)
    periods_per_year = TRADING_DAYS / step_sessions
    replicates = moving_block_bootstrap(excess.size, bootstrap["blockLength"], bootstrap["reps"], bootstrap["seed"], lambda index: float(excess[index].mean()))
    interval = percentile_interval(replicates)
    b_daily = np.diff(np.concatenate(([1.0], basket.equity))) / np.concatenate(([1.0], basket.equity))[:-1]
    u_daily = np.diff(np.concatenate(([1.0], universe.equity))) / np.concatenate(([1.0], universe.equity))[:-1]
    active = b_daily - u_daily
    tracking = float(active.std(ddof=1) * np.sqrt(TRADING_DAYS))
    funds = {}
    for symbol in (equal_weight, market):
        prices = fund_on_calendar(panel, symbol)
        funds[symbol] = path_stats(prices[basket.sessions] / prices[int(sessions[0])])
    sector_counts = [len(set(panel.sectors[names].tolist())) for names in basket.holdings]
    return {
        "size": size,
        "maxPerSector": max_per_sector,
        "rebalanceSessions": step_sessions,
        "costBpsPerSide": cost * 1e4,
        "from": str(panel.dates[int(sessions[0])]),
        "to": str(panel.dates[int(sessions[-1])]),
        "periods": int(excess.size),
        "basket": path_stats(basket.equity),
        "universe": path_stats(universe.equity),
        "equalWeightFund": funds[equal_weight],
        "marketFund": funds[market],
        "turnover": float(basket.turnovers[1:].mean()) if basket.turnovers.size > 1 else None,
        "sectorsHeld": float(np.mean(sector_counts)),
        "excess": {
            "perPeriod": test.mean if test else None,
            "annual": test.mean * periods_per_year if test else None,
            "t": test.t if test else None,
            "p": test.p if test else None,
            "annualInterval": [interval[0] * periods_per_year, interval[1] * periods_per_year] if interval else None,
            "beatShare": float((excess > 0).mean()),
            "trackingError": tracking,
            "informationRatio": float(active.mean() * TRADING_DAYS / tracking) if tracking > 0 else None,
        },
    }
