"""Descriptive diagnostics of a fitted ranking: what it buys and where its IC comes from.

These were added on 2026-11-11 after the main-window results were seen and before the holdout window was opened.
They take no part in the adoption rule. They exist because the universe holds only today's index members, and a
ranking fitted on survivors can look predictive for a reason that has nothing to do with foresight: of the stocks
that fell hard, the data holds only the ones that pulled through; the ones that did not are missing at every date.
A model can learn "buy what fell" from that, and in this data the trade looks better than it was.

Three views of the primary model:
  - tilt: the mean rank correlation of its score with a few plain characteristics (does it buy the volatile and the
    beaten-down?),
  - feature ICs: what each characteristic alone did in this universe, to compare with the side the literature
    expects, and
  - size terciles: the score's IC among the smallest, middle and largest third of the cross-section by dollar volume.
    A large index member rarely leaves the index over one bad stretch, so the artifact should be weakest among them.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .evaluate import Context, signal_dates
from .features import FEATURE_INDEX
from .stats import spearman, t_test

#: Characteristics the tilt and the feature ICs report, with the side the literature expects to outperform
#: (+1 high values, -1 low values, 0 no settled expectation).
CHARACTERISTICS: dict[str, int] = {
    "mom_12_1": 1,
    "rev_1m": -1,
    "high52": 1,
    "vol_252": -1,
    "beta_252": -1,
    "maxdd_252": 1,
    "idio_vol_252": -1,
    "dollar_volume_63": 0,
}


def prediction_tilt(pred: np.ndarray, raw: np.ndarray, ctx: Context, window: dict[str, str]) -> list[dict[str, Any]]:
    """Mean cross-sectional rank correlation of the score with each characteristic on the window's signal dates."""
    out = []
    for name in CHARACTERISTICS:
        values = raw[:, :, FEATURE_INDEX[name]]
        correlations = []
        for d in signal_dates(ctx, window, 0):
            rows = ctx.eligible[d] & np.isfinite(pred[d]) & np.isfinite(values[d])
            if rows.sum() >= ctx.min_stocks:
                rho = spearman(pred[d, rows], values[d, rows])
                if rho is not None:
                    correlations.append(rho)
        out.append({"feature": name, "correlation": float(np.mean(correlations)) if correlations else None, "dates": len(correlations)})
    return out


def feature_ics(raw: np.ndarray, ctx: Context, window: dict[str, str]) -> list[dict[str, Any]]:
    """Mean rank IC of each characteristic's raw value with same-day excess returns, and the literature's side."""
    out = []
    for name, expected in CHARACTERISTICS.items():
        values = raw[:, :, FEATURE_INDEX[name]]
        ics = []
        for d in signal_dates(ctx, window, 0):
            rows = ctx.eligible[d] & np.isfinite(values[d]) & np.isfinite(ctx.excess[d])
            if rows.sum() >= ctx.min_stocks:
                ic = spearman(values[d, rows], ctx.excess[d, rows])
                if ic is not None:
                    ics.append(ic)
        test = t_test(ics)
        out.append({"feature": name, "expected": expected, "dates": test.n if test else 0, "ic": test.mean if test else None, "t": test.t if test else None})
    return out


def size_terciles(pred: np.ndarray, raw: np.ndarray, ctx: Context, window: dict[str, str], min_stocks: int = 20) -> list[dict[str, Any]]:
    """The score's IC within each third of the cross-section by 63-session dollar volume (1 = smallest)."""
    size = raw[:, :, FEATURE_INDEX["dollar_volume_63"]]
    ics: list[list[float]] = [[], [], []]
    counts: list[list[int]] = [[], [], []]
    for d in signal_dates(ctx, window, 0):
        rows = np.flatnonzero(ctx.eligible[d] & np.isfinite(pred[d]) & np.isfinite(ctx.excess[d]) & np.isfinite(size[d]))
        if rows.size < 3 * min_stocks:
            continue
        order = rows[np.argsort(size[d, rows], kind="stable")]
        for tercile, members in enumerate(np.array_split(order, 3)):
            ic = spearman(pred[d, members], ctx.excess[d, members])
            if ic is not None:
                ics[tercile].append(ic)
                counts[tercile].append(int(members.size))
    out = []
    for tercile in range(3):
        test = t_test(ics[tercile])
        out.append({"tercile": tercile + 1, "dates": test.n if test else 0, "stocks": int(np.median(counts[tercile])) if counts[tercile] else None, "ic": test.mean if test else None, "t": test.t if test else None})
    return out
