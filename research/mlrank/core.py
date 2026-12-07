"""What holding a broad index fund has been like, over every holding period the data contains.

For each fund and each holding length, every window that starts on a 21-session grid is measured from the fund's
dividend-adjusted closes: its annualized return, whether it ended above water, and its deepest fall on the way. The
windows overlap heavily (a 10-year window starting a month later shares 119 of 120 months), so the table describes
the history the fund has had; it is not a sample of independent outcomes and not a forecast.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .data import Bars

TRADING_DAYS = 252


def window_outcomes(prices: np.ndarray, years: int, step: int) -> dict[str, Any] | None:
    """Outcomes of every `years`-long window starting each `step` sessions. None when the history holds none."""
    width = years * TRADING_DAYS
    starts = np.arange(0, prices.size - width, step)
    if starts.size == 0:
        return None
    annual = np.empty(starts.size)
    drawdown = np.empty(starts.size)
    for j, s in enumerate(starts):
        window = prices[s : s + width + 1]
        annual[j] = (window[-1] / window[0]) ** (1 / years) - 1
        drawdown[j] = (window / np.maximum.accumulate(window) - 1).min()
    quantiles = np.quantile(annual, [0.05, 0.25, 0.5, 0.75, 0.95])
    return {
        "years": years,
        "windows": int(starts.size),
        "positiveShare": float((annual > 0).mean()),
        "annualReturn": {
            "worst": float(annual.min()),
            "p05": float(quantiles[0]),
            "p25": float(quantiles[1]),
            "median": float(quantiles[2]),
            "p75": float(quantiles[3]),
            "p95": float(quantiles[4]),
            "best": float(annual.max()),
        },
        "drawdown": {"median": float(np.median(drawdown)), "worst": float(drawdown.min())},
    }


def deepest_drawdown(bars: Bars) -> dict[str, Any]:
    """The fund's deepest peak-to-trough fall, when it happened and how long the close took to return to the peak."""
    p = bars.adj_close
    peak = np.maximum.accumulate(p)
    under = p / peak - 1
    trough = int(np.argmin(under))
    top = int(np.flatnonzero(p[: trough + 1] == peak[trough])[-1])
    later = np.flatnonzero(p[trough:] >= peak[trough])
    recovered = int(trough + later[0]) if later.size else None
    # Longest stretch below a previous peak, in sessions.
    longest = 0
    run = 0
    for below in under < 0:
        run = run + 1 if below else 0
        longest = max(longest, run)
    return {
        "depth": float(under[trough]),
        "peak": str(bars.dates[top]),
        "trough": str(bars.dates[trough]),
        "recovered": str(bars.dates[recovered]) if recovered is not None else None,
        "sessionsToRecover": int(recovered - top) if recovered is not None else None,
        "longestUnderwaterSessions": int(longest),
    }


def fund_history(bars: Bars, years: list[int], step: int) -> dict[str, Any]:
    """Everything the long-term page shows about one fund."""
    p = bars.adj_close
    span = (bars.dates[-1] - bars.dates[0]).astype(int) / 365.25
    return {
        "symbol": bars.symbol,
        "from": str(bars.dates[0]),
        "to": str(bars.dates[-1]),
        "years": float(span),
        "annualReturn": float((p[-1] / p[0]) ** (1 / span) - 1),
        "deepestDrawdown": deepest_drawdown(bars),
        "windows": [row for row in (window_outcomes(p, length, step) for length in years) if row is not None],
    }
