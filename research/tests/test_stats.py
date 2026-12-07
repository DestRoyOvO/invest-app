import math

import numpy as np
import pytest
from scipy import stats as sps

from mlrank.stats import (
    average_ranks,
    benjamini_hochberg,
    holm,
    minimum_detectable_ic,
    moving_block_bootstrap,
    newey_west,
    pearson,
    percentile_interval,
    quintile_sort,
    spearman,
    t_test,
    turnover,
)


def test_ranks_average_ties():
    assert average_ranks(np.array([10.0, 20.0, 10.0, 30.0])).tolist() == [1.5, 3.0, 1.5, 4.0]


def test_spearman_matches_scipy_with_ties():
    rng = np.random.default_rng(1)
    x = np.round(rng.normal(size=200), 1)
    y = 0.3 * x + rng.normal(size=200)
    assert spearman(x, y) == pytest.approx(sps.spearmanr(x, y).statistic, abs=1e-12)


def test_correlations_refuse_what_they_cannot_support():
    assert spearman(np.array([1.0, 2.0]), np.array([1.0, 2.0])) is None
    assert pearson(np.array([1.0, 1.0, 1.0]), np.array([1.0, 2.0, 3.0])) is None


def test_t_test_matches_scipy():
    rng = np.random.default_rng(2)
    xs = rng.normal(0.02, 0.2, 60)
    ours = t_test(xs)
    theirs = sps.ttest_1samp(xs, 0.0)
    assert ours is not None
    assert ours.t == pytest.approx(theirs.statistic, rel=1e-12)
    assert ours.p == pytest.approx(theirs.pvalue, rel=1e-10)
    assert ours.sd == pytest.approx(np.std(xs, ddof=1))
    assert t_test([1.0]) is None


def test_newey_west_without_lags_is_the_plain_standard_error():
    rng = np.random.default_rng(3)
    xs = rng.normal(0.01, 0.1, 500)
    test = newey_west(xs, 0)
    assert test is not None and test.se == pytest.approx(math.sqrt(np.var(xs) / xs.size))


def test_newey_west_widens_the_error_of_a_persistent_series():
    rng = np.random.default_rng(4)
    noise = rng.normal(size=2000)
    series = np.convolve(noise, np.ones(12) / 12, mode="valid")  # a 12-period moving average: overlapping windows
    plain = newey_west(series, 0)
    robust = newey_west(series, 12)
    assert plain is not None and robust is not None and robust.se > 2 * plain.se


def test_newey_west_matches_a_direct_bartlett_sum():
    xs = np.array([0.3, -0.1, 0.4, 0.2, -0.2, 0.1, 0.5, -0.3])
    e = xs - xs.mean()
    n = xs.size
    long_run = (e @ e) / n
    for l in (1, 2):
        long_run += 2 * (1 - l / 3) * (e[l:] @ e[:-l]) / n
    assert newey_west(xs, 2).se == pytest.approx(math.sqrt(long_run / n))


def test_holm_and_benjamini_hochberg_on_a_worked_example():
    p = [0.01, 0.04, 0.03, 0.005]
    assert holm(p) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert holm([0.5, 0.9]) == pytest.approx([1.0, 1.0])


def test_quintile_sort_groups_and_spread():
    x = np.arange(10.0)
    y = np.arange(10.0) * 2
    sort = quintile_sort(x, y)
    assert sort is not None
    assert sort.means == (1.0, 5.0, 9.0, 13.0, 17.0)
    assert sort.spread == 16.0
    assert sorted(sort.top.tolist()) == [8, 9]
    assert sorted(sort.bottom.tolist()) == [0, 1]
    assert quintile_sort(np.arange(4.0), np.arange(4.0)) is None


def test_turnover_counts_new_members():
    assert turnover({1, 2, 3}, [2, 3, 4, 5]) == 0.5
    assert turnover({1}, []) is None


def test_minimum_detectable_ic_formula():
    n, sd = 71, 0.15
    expected = (sps.t.ppf(0.975, n - 1) + sps.norm.ppf(0.8)) * sd / math.sqrt(n)
    assert minimum_detectable_ic(sd, n) == pytest.approx(expected)
    assert minimum_detectable_ic(0.0, 10) is None


def test_bootstrap_is_reproducible_and_brackets_the_mean():
    rng = np.random.default_rng(5)
    xs = rng.normal(0.5, 1.0, 400)
    stat = lambda index: float(xs[index].mean())  # noqa: E731
    a = moving_block_bootstrap(xs.size, 10, 500, 99, stat)
    b = moving_block_bootstrap(xs.size, 10, 500, 99, stat)
    assert np.array_equal(a, b)
    lo, hi = percentile_interval(a)
    assert lo < xs.mean() < hi
    assert hi - lo < 0.5
