"""Purged walk-forward training.

At a refit date the model may only learn from signal dates whose whole label window has already closed: a label
formed on grid session g spans g + 1 .. g + h, so g is usable at session k only when g + h <= k. That purge is what
the notebooks this replaces lacked, along with a validation slice of its own: there, the fold that picked the number
of trees was the fold that was scored.

Here every refit
  1. takes the purged training dates,
  2. holds out the latest `inner_validation_dates` of them, trains on the earlier ones (purged against the first
     held-out date) and picks the hyperparameter with the best mean rank IC on the held-out slice,
  3. refits on all training dates with that choice, and
  4. predicts the dates until the next refit.
The dates being predicted never enter a fit or a choice.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .stats import spearman


def purged_train_dates(grid_k: np.ndarray, k_now: int, h: int, before: int | None = None) -> np.ndarray:
    """Grid indices whose h-session label has closed by session `k_now` (optionally only those before grid index
    `before`)."""
    usable = np.flatnonzero(grid_k + h <= k_now)
    return usable if before is None else usable[usable < before]


def stack(x: np.ndarray, y: np.ndarray, eligible: np.ndarray, dates: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Training rows of the given grid dates: eligible stocks with a label."""
    mask = eligible[dates] & np.isfinite(y[dates])
    return x[dates][mask], y[dates][mask]


def validation_ic(predict: Callable[[np.ndarray], np.ndarray], x: np.ndarray, y: np.ndarray, eligible: np.ndarray, dates: np.ndarray) -> float | None:
    """Mean rank IC of predictions with the label over the given dates."""
    ics: list[float] = []
    for d in dates:
        rows = eligible[d] & np.isfinite(y[d])
        if rows.sum() < 5:
            continue
        ic = spearman(predict(x[d][rows]), y[d][rows])
        if ic is not None:
            ics.append(ic)
    return float(np.mean(ics)) if ics else None


@dataclass
class Refit:
    grid_index: int
    train_dates: int
    train_rows: int
    chosen: Any
    validation: dict[str, float | None]


@dataclass
class WalkForwardResult:
    predictions: np.ndarray  # (grid dates, stocks), NaN where the model made none
    refits: list[Refit] = field(default_factory=list)


def choose(spec: Any, x: np.ndarray, y: np.ndarray, eligible: np.ndarray, grid_k: np.ndarray, train: np.ndarray, h: int, inner_validation_dates: int) -> tuple[Any, dict[str, float | None]]:
    """Steps 1-2 of a refit: the hyperparameter with the best validation IC inside the training window. Ties and
    missing scores go to the first candidate, which each spec orders as its most conservative."""
    val = train[-inner_validation_dates:]
    inner = train[grid_k[train] + h <= grid_k[val[0]]]
    xi, yi = stack(x, y, eligible, inner)
    path = spec.fit_path(xi, yi)
    scores: dict[Any, float | None] = {}
    for candidate in spec.candidates():
        scores[candidate] = validation_ic(lambda rows, c=candidate: spec.predict_path(path, rows, c), x, y, eligible, val)
    best = spec.candidates()[0]
    for candidate in spec.candidates():
        score = scores[candidate]
        if score is not None and (scores[best] is None or score > scores[best] + 1e-12):
            best = candidate
    return best, {str(candidate): score for candidate, score in scores.items()}


def walk_forward(
    spec: Any,
    x: np.ndarray,
    y: np.ndarray,
    eligible: np.ndarray,
    grid_k: np.ndarray,
    h: int,
    *,
    first: int,
    refit_every: int,
    min_train_dates: int,
    inner_validation_dates: int,
    log: Callable[[str], None] | None = None,
) -> WalkForwardResult:
    """Out-of-sample predictions for every grid date from index `first` on.

    x: (dates, stocks, features) ranked features; y: (dates, stocks) ranked labels, NaN where the label does not exist
    yet; eligible: (dates, stocks); grid_k: the calendar session of each grid date.
    """
    n_dates = grid_k.size
    result = WalkForwardResult(np.full(y.shape, np.nan))
    for r in range(first, n_dates, refit_every):
        train = purged_train_dates(grid_k, int(grid_k[r]), h, before=r)
        train = train[np.isfinite(y[train]).any(axis=1)]
        if train.size < min_train_dates:
            raise ValueError(f"Only {train.size} training dates at grid index {r}; the config asks for {min_train_dates}.")
        if train.size <= inner_validation_dates:
            raise ValueError("The inner validation slice would leave no training dates.")
        chosen, scores = choose(spec, x, y, eligible, grid_k, train, h, inner_validation_dates)
        xt, yt = stack(x, y, eligible, train)
        model = spec.fit_final(xt, yt, chosen)
        for d in range(r, min(r + refit_every, n_dates)):
            rows = eligible[d]
            if rows.any():
                result.predictions[d, rows] = spec.predict_final(model, x[d][rows])
        result.refits.append(Refit(r, int(train.size), int(yt.size), chosen, scores))
        if log:
            log(f"    refit {len(result.refits):2d} at grid {r}: {train.size} dates, {yt.size} rows, chose {chosen}")
    return result


@dataclass
class LiveModel:
    spec: Any
    model: Any
    chosen: Any
    train_dates: int
    train_rows: int
    last_label_session: int


def fit_live(
    spec: Any,
    x: np.ndarray,
    y: np.ndarray,
    eligible: np.ndarray,
    grid_k: np.ndarray,
    h: int,
    *,
    k_now: int,
    inner_validation_dates: int,
) -> LiveModel:
    """The model that scores today: trained on every grid date whose label has closed by session `k_now`, with the
    hyperparameter chosen the same way as in the walk-forward."""
    train = purged_train_dates(grid_k, k_now, h)
    train = train[np.isfinite(y[train]).any(axis=1)]
    chosen, _ = choose(spec, x, y, eligible, grid_k, train, h, inner_validation_dates)
    xt, yt = stack(x, y, eligible, train)
    return LiveModel(spec, spec.fit_final(xt, yt, chosen), chosen, int(train.size), int(yt.size), int(grid_k[train[-1]] + h))
