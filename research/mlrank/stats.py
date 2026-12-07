"""Statistics for the research: the Python twin of lib/research-stats.ts.

Every function is pure and mirrors the definition the app's own factor research uses (average ranks for ties,
n - 1 degrees of freedom, a Bartlett kernel for Newey-West, quintiles of floor(position * 5 / n)), so a number
computed here means the same thing as the one next to it in the app. A statistic the input cannot support returns
None, never NaN.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from scipy import stats as sps


def average_ranks(values: np.ndarray) -> np.ndarray:
    """Ranks 1..n in ascending order; tied values share the average of their ranks."""
    return sps.rankdata(np.asarray(values, dtype=float), method="average")


def pearson(x: np.ndarray, y: np.ndarray) -> float | None:
    """Pearson correlation; None below two pairs or when either side does not vary."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.shape != y.shape or x.size < 2:
        return None
    dx = x - x.mean()
    dy = y - y.mean()
    sxx = float(dx @ dx)
    syy = float(dy @ dy)
    if not (sxx > 0 and syy > 0):
        return None
    return float(dx @ dy) / math.sqrt(sxx * syy)


def spearman(x: np.ndarray, y: np.ndarray) -> float | None:
    """Spearman rank correlation (the rank IC of a signal x with a forward return y); None below three pairs."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.shape != y.shape or x.size < 3:
        return None
    return pearson(average_ranks(x), average_ranks(y))


@dataclass(frozen=True)
class MeanTest:
    n: int
    mean: float
    sd: float | None
    se: float | None
    t: float | None
    p: float | None


def t_test(xs: Sequence[float]) -> MeanTest | None:
    """Two-sided t-test of a mean against zero (sample standard deviation, n - 1 degrees of freedom)."""
    a = np.asarray(xs, dtype=float)
    n = a.size
    if n < 2:
        return None
    mean = float(a.mean())
    sd = float(a.std(ddof=1))
    se = sd / math.sqrt(n)
    if not se > 0:
        return MeanTest(n, mean, sd, None, None, None)
    t = mean / se
    return MeanTest(n, mean, sd, se, t, float(2 * sps.t.sf(abs(t), n - 1)))


def newey_west(xs: Sequence[float], lag: int) -> MeanTest | None:
    """Newey-West (1987) test of a mean with a Bartlett kernel; the p-value uses the normal distribution.

    Overlapping h-period returns make consecutive statistics correlated, so `lag` must cover the overlap. The lag is
    capped at n - 1.
    """
    a = np.asarray(xs, dtype=float)
    n = a.size
    if n < 2 or lag < 0:
        return None
    mean = float(a.mean())
    e = a - mean
    long_run = float(e @ e) / n
    max_lag = min(int(lag), n - 1)
    for l in range(1, max_lag + 1):
        gamma = float(e[l:] @ e[:-l]) / n
        long_run += 2 * (1 - l / (max_lag + 1)) * gamma
    sd = float(a.std(ddof=1))
    if not long_run > 0:
        return MeanTest(n, mean, sd, None, None, None)
    se = math.sqrt(long_run / n)
    t = mean / se
    return MeanTest(n, mean, sd, se, t, float(2 * sps.norm.sf(abs(t))))


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm (1979) step-down adjusted p-values, in the input order (family-wise error rate)."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: (p_values[i], i))
    out = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[i]))
        out[i] = running
    return out


def benjamini_hochberg(p_values: Sequence[float]) -> list[float]:
    """Benjamini-Hochberg (1995) step-up q-values, in the input order (false discovery rate)."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: (p_values[i], i))
    out = [0.0] * m
    running = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]
        running = min(running, min(1.0, m * p_values[i] / (rank + 1)))
        out[i] = running
    return out


@dataclass(frozen=True)
class QuintileSort:
    means: tuple[float, float, float, float, float]
    spread: float
    top: np.ndarray
    bottom: np.ndarray


def quintile_sort(x: np.ndarray, y: np.ndarray) -> QuintileSort | None:
    """Sorts by x (ties by input order) into five near-equal groups and averages y in each; None below five rows."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n = x.size
    if n < 5 or y.size != n:
        return None
    order = np.argsort(x, kind="stable")
    group = (np.arange(n) * 5) // n
    means = tuple(float(y[order[group == q]].mean()) for q in range(5))
    return QuintileSort(means, means[4] - means[0], order[group == 4], order[group == 0])  # type: ignore[arg-type]


def turnover(previous: set, current: Sequence) -> float | None:
    """Share of the current members that were not members before (one rebalance of a portfolio)."""
    if len(current) == 0:
        return None
    return sum(1 for member in current if member not in previous) / len(current)


def minimum_detectable_ic(sd_ic: float, n: int, alpha: float = 0.05, power: float = 0.8) -> float | None:
    """Smallest true mean IC a two-sided t-test at `alpha` detects with the given power over n independent dates."""
    if not (sd_ic > 0) or n < 2:
        return None
    critical = float(sps.t.ppf(1 - alpha / 2, n - 1))
    return (critical + float(sps.norm.ppf(power))) * sd_ic / math.sqrt(n)


def moving_block_bootstrap(
    n: int,
    block_length: int,
    reps: int,
    seed: int,
    statistic: Callable[[np.ndarray], float | None],
) -> np.ndarray:
    """Moving-block bootstrap (Kunsch 1989) over a series of length n.

    Each replicate draws ceil(n / block_length) blocks of consecutive indices with uniform starts, cut to n indices,
    and passes them to `statistic`. Returns the finite replicate values in draw order.
    """
    if n <= 0:
        return np.empty(0)
    length = max(1, min(int(block_length), n))
    starts = n - length + 1
    blocks = math.ceil(n / length)
    rng = np.random.default_rng(seed)
    out: list[float] = []
    offsets = np.arange(length)
    for _ in range(reps):
        first = rng.integers(0, starts, size=blocks)
        index = (first[:, None] + offsets[None, :]).reshape(-1)[:n]
        value = statistic(index)
        if value is not None and math.isfinite(value):
            out.append(float(value))
    return np.asarray(out)


def percentile_interval(values: np.ndarray, level: float = 0.95) -> tuple[float, float] | None:
    """Two-sided percentile interval of bootstrap replicates."""
    if len(values) == 0:
        return None
    lo, hi = np.quantile(values, [(1 - level) / 2, 1 - (1 - level) / 2])
    return float(lo), float(hi)
