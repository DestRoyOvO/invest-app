"""What the data does forecast over a long holding period: risk.

The app's short-horizon calibration (lib/risk-calibration.json) shows that trailing volatility ranks next quarter's
volatility. A buy-and-hold reader needs the yearly version: does a stock's trailing one-year volatility say how rough
its next year will be? This module measures that on the research universe and builds the per-stock risk profile the
long-term page lists. Nothing here predicts a return.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .data import Bars, Panel
from .features import FEATURE_INDEX
from .stats import spearman, t_test

TRADING_DAYS = 252


def _quintiles(values: np.ndarray) -> np.ndarray:
    """Quintile 0..4 of each value (lowest first), groups of near-equal size as quintileOf in lib/research-stats.ts."""
    order = np.argsort(values, kind="stable")
    out = np.empty(values.size, dtype=int)
    out[order] = (np.arange(values.size) * 5) // values.size
    return out


def forward_paths(panel: Panel, k: int, horizon: int, members: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Adjusted closes from session k to k + horizon for the members that have every one of them, as ratios to the
    close of k. Returns (paths with one column per kept stock, the kept stock indices)."""
    prices = panel.adj_close[k : k + horizon + 1, members]
    full = np.isfinite(prices).all(axis=0)
    kept = members[full]
    paths = prices[:, full] / prices[0, full]
    return paths, kept


def calibrate(
    panel: Panel,
    grid_k: np.ndarray,
    eligible: np.ndarray,
    raw: np.ndarray,
    *,
    window_from: str,
    horizon: int,
    deep_drawdown: float,
    loss: float,
    subperiods: list[dict[str, str]],
    min_stocks: int,
    step: int,
) -> dict[str, Any]:
    """Trailing 252-session volatility against the next `horizon` sessions.

    On every grid date from `window_from` with a full forward window, the cross-section is cut into quintiles of
    trailing volatility. Per quintile: how often the stock fell `deep_drawdown` or more from a peak, how often it
    lost `loss` or more, the median return and the median realized volatility. The windows of neighbouring grid dates
    overlap, so the shares describe frequencies; the persistence test uses non-overlapping dates only.
    """
    vol = raw[:, :, FEATURE_INDEX["vol_252"]]
    dates = panel.dates[grid_k]
    start = np.datetime64(window_from, "D")
    usable = [d for d in range(grid_k.size) if dates[d] >= start and grid_k[d] + horizon < panel.n_sessions]
    stride = max(1, horizon // step)
    records: list[tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    persistence: list[float] = []
    for position, d in enumerate(usable):
        members = np.flatnonzero(eligible[d] & np.isfinite(vol[d]))
        if members.size < min_stocks:
            continue
        paths, kept = forward_paths(panel, int(grid_k[d]), horizon, members)
        if kept.size < min_stocks:
            continue
        trailing = vol[d, kept]
        drawdown = (paths / np.maximum.accumulate(paths, axis=0) - 1).min(axis=0)
        total = paths[-1] - 1
        daily = paths[1:] / paths[:-1] - 1
        realized = daily.std(axis=0, ddof=1) * math.sqrt(TRADING_DAYS)
        records.append((d, _quintiles(trailing), trailing, drawdown, total, realized))
        if position % stride == 0:
            ic = spearman(trailing, realized)
            if ic is not None:
                persistence.append(ic)

    def table(rows: list) -> list[dict[str, Any]]:
        out = []
        for q in range(5):
            trailing = np.concatenate([row[2][row[1] == q] for row in rows]) if rows else np.empty(0)
            drawdown = np.concatenate([row[3][row[1] == q] for row in rows]) if rows else np.empty(0)
            total = np.concatenate([row[4][row[1] == q] for row in rows]) if rows else np.empty(0)
            realized = np.concatenate([row[5][row[1] == q] for row in rows]) if rows else np.empty(0)
            out.append(
                {
                    "quintile": q + 1,
                    "observations": int(trailing.size),
                    "medianVolatility": float(np.median(trailing)) if trailing.size else None,
                    "deepDrawdownShare": float((drawdown <= deep_drawdown).mean()) if drawdown.size else None,
                    "lossShare": float((total <= loss).mean()) if total.size else None,
                    "medianDrawdown": float(np.median(drawdown)) if drawdown.size else None,
                    "medianReturn": float(np.median(total)) if total.size else None,
                    "medianRealizedVolatility": float(np.median(realized)) if realized.size else None,
                }
            )
        return out

    def inside(d: int, window: dict[str, str]) -> bool:
        return bool(np.datetime64(window["from"], "D") <= dates[d] <= np.datetime64(window["to"], "D"))

    test = t_test(persistence)
    return {
        "horizon": horizon,
        "from": str(dates[usable[0]]) if usable else None,
        "to": str(dates[usable[-1]]) if usable else None,
        "dates": len(records),
        "deepDrawdown": deep_drawdown,
        "loss": loss,
        "persistence": {
            "dates": len(persistence),
            "mean": test.mean if test else None,
            "min": float(min(persistence)) if persistence else None,
            "t": test.t if test else None,
        },
        "quintiles": table(records),
        "subperiods": [
            {"from": window["from"], "to": window["to"], "deepDrawdownShare": [row["deepDrawdownShare"] for row in table([r for r in records if inside(r[0], window)])]}
            for window in subperiods
        ],
    }


def forecast_volatility(log_returns: np.ndarray) -> float | None:
    """The app's volatility forecast (lib/risk-forecast.ts): sqrt(0.5 * var20 + 0.5 * var252) of daily log returns,
    annualized. None without 252 returns."""
    if log_returns.size < 252 or not np.isfinite(log_returns[-252:]).all():
        return None
    var20 = float(np.var(log_returns[-20:], ddof=1))
    var252 = float(np.var(log_returns[-252:], ddof=1))
    return math.sqrt(0.5 * var20 + 0.5 * var252) * math.sqrt(TRADING_DAYS)


def max_drawdown(prices: np.ndarray) -> float | None:
    p = prices[np.isfinite(prices)]
    if p.size < 2:
        return None
    return float((p / np.maximum.accumulate(p) - 1).min())


def profile(bars: Bars, raw_row: np.ndarray, *, drawdown_sessions: int) -> dict[str, Any]:
    """One stock's descriptive risk figures on the last session: trailing volatility and beta (the model's own
    features), the app's volatility forecast, and the deepest fall of the last `drawdown_sessions` sessions."""
    p = bars.adj_close
    log_returns = np.diff(np.log(p)) if p.size > 1 else np.empty(0)
    value = lambda name: (float(raw_row[FEATURE_INDEX[name]]) if np.isfinite(raw_row[FEATURE_INDEX[name]]) else None)  # noqa: E731
    return {
        "volatility": value("vol_252"),
        "volatility63": value("vol_63"),
        "beta": value("beta_252"),
        "forecastVolatility": forecast_volatility(log_returns),
        "maxDrawdown": max_drawdown(p[-drawdown_sessions:]),
        "drawdownSessions": int(min(drawdown_sessions, p.size)),
        "historyYears": float(p.size / TRADING_DAYS),
    }
