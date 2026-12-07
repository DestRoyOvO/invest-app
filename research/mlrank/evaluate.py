"""Out-of-sample tests of a ranking, in the design of the app's own factor research (lib/research.ts).

The statistic is the mean cross-sectional Spearman IC of a prediction with same-day excess returns on non-overlapping
signal dates, tested with a t-test across dates. Around it: the IC on every grid date with a Newey-West t, the t of
each grid phase, the sign in each subperiod, the quintile spread, the top quintile's turnover and its excess return
after costs, the sector-neutral and beta-adjusted ICs, and the IC without the biggest ex-post winners.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from .data import Panel
from .stats import MeanTest, average_ranks, newey_west, pearson, quintile_sort, spearman, t_test, turnover

TRADING_DAYS = 252


@dataclass
class Context:
    """Everything one horizon's tests need besides the predictions."""

    dates: np.ndarray  # (grid dates,) datetime64[D]
    grid_k: np.ndarray  # (grid dates,) calendar session of each grid date
    eligible: np.ndarray  # (grid dates, stocks)
    excess: np.ndarray  # (grid dates, stocks) excess forward return, NaN where it does not exist
    excess_beta: np.ndarray  # the same, net of trailing beta times the market's return
    sectors: np.ndarray  # (stocks,)
    h: int
    step: int  # sessions between grid dates
    min_stocks: int
    cost: float  # trading cost per side, as a fraction
    winners: np.ndarray  # (stocks,) the ex-post winners dropped by one robustness check

    @property
    def stride(self) -> int:
        """Grid dates between two non-overlapping signals."""
        return max(1, self.h // self.step)


@dataclass
class DateResult:
    d: int
    n: int
    ic: float
    spread: float
    top_excess: float
    top: np.ndarray
    sector_ic: float | None


def evaluate_date(pred: np.ndarray, excess: np.ndarray, sectors: np.ndarray, d: int, min_stocks: int, drop: np.ndarray | None = None) -> DateResult | None:
    """One signal date: the rank IC with same-day excess returns, the quintile spread, the top quintile and the
    sector-neutral IC (both rank vectors demeaned within each sector). None below `min_stocks` usable stocks."""
    rows = np.isfinite(pred) & np.isfinite(excess)
    if drop is not None:
        rows &= ~drop
    idx = np.flatnonzero(rows)
    if idx.size < min_stocks:
        return None
    x = pred[idx]
    y = excess[idx]
    ic = spearman(x, y)
    sort = quintile_sort(x, y)
    if ic is None or sort is None:
        return None
    rx = average_ranks(x)
    ry = average_ranks(y)
    dx = np.empty(idx.size)
    dy = np.empty(idx.size)
    for sector in np.unique(sectors[idx]):
        members = sectors[idx] == sector
        dx[members] = rx[members] - rx[members].mean()
        dy[members] = ry[members] - ry[members].mean()
    return DateResult(d, int(idx.size), ic, sort.spread, sort.means[4], idx[sort.top], pearson(dx, dy))


def in_window(dates: np.ndarray, window: dict[str, str]) -> np.ndarray:
    return (dates >= np.datetime64(window["from"], "D")) & (dates <= np.datetime64(window["to"], "D"))


def signal_dates(ctx: Context, window: dict[str, str], phase: int | None = 0) -> np.ndarray:
    """Grid indices of the window's signal dates: every `stride`-th one starting at `phase` (non-overlapping labels),
    or all of them when phase is None."""
    inside = np.flatnonzero(in_window(ctx.dates, window))
    if inside.size == 0 or phase is None:
        return inside
    return np.arange(inside[0] + phase, inside[-1] + 1, ctx.stride)


def date_results(pred: np.ndarray, ctx: Context, indices: np.ndarray, *, excess: np.ndarray | None = None, drop: np.ndarray | None = None) -> list[DateResult]:
    source = ctx.excess if excess is None else excess
    rows = [evaluate_date(pred[d], source[d], ctx.sectors, int(d), ctx.min_stocks, drop) for d in indices]
    return [row for row in rows if row is not None]


def _mean(values: list[float]) -> float | None:
    return float(np.mean(values)) if values else None


def _sign(x: float | None) -> int:
    return 0 if x is None or x == 0 else (1 if x > 0 else -1)


def _test_fields(test: MeanTest | None) -> dict[str, Any]:
    return {"dates": test.n if test else 0, "ic": test.mean if test else None, "sd": test.sd if test else None, "t": test.t if test else None, "p": test.p if test else None}


def summarize(pred: np.ndarray, ctx: Context, window: dict[str, str], subperiods: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Every statistic of one model at one horizon over one window (see the module docstring)."""
    rows = date_results(pred, ctx, signal_dates(ctx, window, 0))
    ics = [row.ic for row in rows]
    test = t_test(ics)
    spread = t_test([row.spread for row in rows])
    top = t_test([row.top_excess for row in rows])

    every = date_results(pred, ctx, signal_dates(ctx, window, None))
    all_dates = newey_west([row.ic for row in every], ctx.stride)

    phases: list[float] = []
    for phase in range(ctx.stride):
        phase_test = t_test([row.ic for row in date_results(pred, ctx, signal_dates(ctx, window, phase))])
        if phase_test and phase_test.t is not None:
            phases.append(phase_test.t)

    turnovers: list[float] = []
    for before, after in zip(rows, rows[1:]):
        if after.d - before.d == ctx.stride:
            share = turnover(set(before.top.tolist()), after.top.tolist())
            if share is not None:
                turnovers.append(share)
    mean_turnover = _mean(turnovers)
    periods_per_year = TRADING_DAYS / ctx.h
    gross = top.mean if top else None
    net = None if gross is None or mean_turnover is None else (gross - 2 * ctx.cost * mean_turnover) * periods_per_year

    sub_ic = [_mean([row.ic for row in rows if in_window(ctx.dates[row.d : row.d + 1], sub)[0]]) for sub in (subperiods or [])]
    indices = signal_dates(ctx, window, 0)
    return {
        **_test_fields(test),
        "allDates": {"dates": all_dates.n if all_dates else 0, "ic": all_dates.mean if all_dates else None, "t": all_dates.t if all_dates else None},
        "phaseT": [min(phases), max(phases)] if phases else None,
        "subperiodIc": sub_ic,
        "signs": [_sign(value) for value in sub_ic],
        "spread": spread.mean if spread else None,
        "spreadT": spread.t if spread else None,
        "topExcess": gross,
        "topExcessT": top.t if top else None,
        "turnover": mean_turnover,
        "netTopExcessAnnual": net,
        "sectorNeutralIc": _mean([row.sector_ic for row in rows if row.sector_ic is not None]),
        "betaAdjustedIc": _mean([row.ic for row in date_results(pred, ctx, indices, excess=ctx.excess_beta)]),
        "exWinnersIc": _mean([row.ic for row in date_results(pred, ctx, indices, drop=ctx.winners)]),
        "stocksPerDate": int(np.median([row.n for row in rows])) if rows else None,
    }


def paired_difference(pred_a: np.ndarray, pred_b: np.ndarray, ctx: Context, window: dict[str, str]) -> dict[str, Any]:
    """Mean of (IC of a minus IC of b) on the dates both have, with its t-test: does a beat b on the same dates?"""
    indices = signal_dates(ctx, window, 0)
    a = {row.d: row.ic for row in date_results(pred_a, ctx, indices)}
    b = {row.d: row.ic for row in date_results(pred_b, ctx, indices)}
    test = t_test([a[d] - b[d] for d in sorted(set(a) & set(b))])
    return {"dates": test.n if test else 0, "difference": test.mean if test else None, "t": test.t if test else None, "p": test.p if test else None}


def ex_post_winners(panel: Panel, k_from: int, k_to: int, share: float, candidates: np.ndarray) -> np.ndarray:
    """The top `share` of the candidate stocks by annualized return from session k_from (or their first bar after
    it) to k_to: hindsight's favourites, which one robustness check leaves out."""
    prices = panel.adj_close[k_from : k_to + 1]
    annual = np.full(panel.n_stocks, np.nan)
    for i in np.flatnonzero(candidates):
        have = np.flatnonzero(np.isfinite(prices[:, i]))
        if have.size < 2:
            continue
        years = (have[-1] - have[0]) / TRADING_DAYS
        if years > 0:
            annual[i] = (prices[have[-1], i] / prices[have[0], i]) ** (1 / years) - 1
    count = int(round(np.isfinite(annual).sum() * share))
    out = np.zeros(panel.n_stocks, dtype=bool)
    if count > 0:
        out[np.argsort(np.where(np.isfinite(annual), -annual, np.inf), kind="stable")[:count]] = True
    return out


# ---------------------------------------------------------------------------
# Hindsight in the universe
# ---------------------------------------------------------------------------


def equal_weight_daily_returns(panel: Panel, grid_k: np.ndarray, eligible: np.ndarray, k_from: int, k_to: int) -> np.ndarray:
    """Daily returns of the universe held in equal weights and rebalanced every session, for sessions k_from + 1 ..
    k_to. A session's members are the cross-section of the latest grid date before it, so membership never looks
    ahead."""
    out = np.full(k_to - k_from, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        for s in range(k_from + 1, k_to + 1):
            d = int(np.searchsorted(grid_k, s, side="left")) - 1
            if d < 0:
                continue
            members = eligible[d]
            r = panel.adj_close[s, members] / panel.adj_close[s - 1, members] - 1
            r = r[np.isfinite(r)]
            if r.size:
                out[s - k_from - 1] = r.mean()
    return out


def annualized_from_returns(returns: np.ndarray) -> float | None:
    r = returns[np.isfinite(returns)]
    if r.size < 2:
        return None
    return float(np.prod(1 + r) ** (TRADING_DAYS / r.size) - 1)


def annualized_from_prices(prices: np.ndarray) -> float | None:
    p = prices[np.isfinite(prices)]
    if p.size < 2 or not p[0] > 0:
        return None
    return float((p[-1] / p[0]) ** (TRADING_DAYS / (p.size - 1)) - 1)


def fund_on_calendar(panel: Panel, symbol: str) -> np.ndarray:
    """A benchmark fund's adjusted close on the panel's calendar (NaN before it existed)."""
    bars = panel.market if symbol == panel.market.symbol else panel.extra[symbol]
    out = np.full(panel.n_sessions, np.nan)
    idx = np.searchsorted(bars.dates, panel.dates)
    idx = np.clip(idx, 0, bars.dates.size - 1)
    hit = bars.dates[idx] == panel.dates
    out[hit] = bars.adj_close[idx[hit]]
    return out


def hindsight(panel: Panel, grid_k: np.ndarray, universes: dict[str, np.ndarray], windows: list[dict[str, str]], market: str, equal_weight: str) -> list[dict[str, Any]]:
    """Annualized return of each universe (equal weights, rebalanced daily) against the equal-weight and the
    cap-weighted S&P 500 funds over the same sessions. The gap is what choosing the list with hindsight is worth
    before any signal is applied."""
    rows = []
    funds = {market: fund_on_calendar(panel, market), equal_weight: fund_on_calendar(panel, equal_weight)}
    for window in windows:
        k_from = panel.index_of(window["from"])
        k_to = panel.last_index_on_or_before(window["to"])
        row: dict[str, Any] = {"from": window["from"], "to": window["to"]}
        for name, eligible in universes.items():
            row[name] = annualized_from_returns(equal_weight_daily_returns(panel, grid_k, eligible, k_from, k_to))
        row["market"] = annualized_from_prices(funds[market][k_from : k_to + 1])
        row["equalWeight"] = annualized_from_prices(funds[equal_weight][k_from : k_to + 1])
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------

RULE = (
    "The ranking meets the rule only if, in the main out-of-sample window, the primary model's mean rank IC on "
    "non-overlapping dates is positive with a two-sided p below alpha, has the same sign in every subperiod, is not "
    "below the no-fit composite's on the same dates, and is positive again in the holdout window. A significantly "
    "negative IC is called inverse; anything else is inconclusive. A ranking that meets the rule is adopted (shown in "
    "the app) only when the universe is point-in-time; on a universe of today's index members alone it is recorded "
    "as meeting the rule and is not adopted."
)


def gate(primary: dict[str, Any], versus_baseline: dict[str, Any], holdout: dict[str, Any] | None, alpha: float, point_in_time: bool) -> dict[str, Any]:
    """Applies the rule above. `holdout` is None while the holdout window is still blind: the verdict can then be
    inconclusive or inverse, but never a pass. `point_in_time` says whether the universe includes the constituents
    that were later removed; without them a pass is recorded and not adopted."""
    ic = primary.get("ic")
    p = primary.get("p")
    significant = ic is not None and p is not None and p < alpha
    same_sign = len(primary.get("signs", [])) > 0 and all(sign == 1 for sign in primary["signs"])
    difference = versus_baseline.get("difference")
    beats = difference is not None and difference >= 0
    holdout_ic = holdout.get("ic") if holdout else None
    confirmed = holdout_ic is not None and holdout_ic > 0
    if significant and ic < 0:
        verdict = "inverse"
    elif significant and ic > 0 and same_sign and beats and confirmed:
        verdict = "pass"
    else:
        verdict = "inconclusive"
    return {
        "verdict": verdict,
        "adopted": verdict == "pass" and point_in_time,
        "blockedBy": "survivor_universe" if verdict == "pass" and not point_in_time else None,
        "pointInTimeUniverse": point_in_time,
        "alpha": alpha,
        "conditions": {
            "significant": bool(significant and ic is not None and ic > 0),
            "sameSignEverySubperiod": bool(same_sign),
            "notBelowComposite": bool(beats),
            "holdoutPositive": None if holdout is None else bool(confirmed),
        },
        "rule": RULE,
    }


def power_row(ctx_h: int, tests: list[dict[str, Any]], alpha: float, power: float) -> dict[str, Any]:
    """Minimum detectable IC at one horizon from the median standard deviation of the models' per-date ICs."""
    from .stats import minimum_detectable_ic

    sds = [row["sd"] for row in tests if row.get("sd")]
    n = min((row["dates"] for row in tests if row.get("dates")), default=0)
    sd = float(np.median(sds)) if sds else None
    mde = minimum_detectable_ic(sd, n, alpha, power) if sd and n >= 2 else None
    return {"days": ctx_h, "dates": n, "sdIc": sd, "minimumDetectableIc": mde, "samplingNoise": None}


def sampling_noise(stocks_per_date: int | None) -> float | None:
    """Standard deviation a per-date rank IC would have from sampling alone: about 1 / sqrt(n - 1)."""
    return None if not stocks_per_date or stocks_per_date < 3 else 1 / math.sqrt(stocks_per_date - 1)
