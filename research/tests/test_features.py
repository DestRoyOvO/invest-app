import dataclasses
import math

import numpy as np
import pytest

from mlrank.data import Bars, Constituent, assemble_panel
from mlrank.features import (
    FEATURE_INDEX,
    FEATURE_NAMES,
    MIN_HISTORY,
    STYLE_FACTORS,
    composite_score,
    compute_features,
    eligibility,
    ema,
    market_returns_on,
    rank_transform,
    stock_features,
    wilder_rsi,
)
from tests.conftest import make_bars, make_panel, sessions


def one_stock(n: int = 420, seed: int = 3) -> tuple[Bars, np.ndarray]:
    rng = np.random.default_rng(seed)
    dates = sessions(n)
    bars = make_bars("AAA", dates, rng)
    market = make_bars("SPY", dates, rng, vol=0.01)
    return bars, market_returns_on(bars, market)


def feature(values: np.ndarray, name: str) -> float:
    return float(values[0, FEATURE_INDEX[name]])


def test_every_feature_exists_on_a_long_enough_history():
    bars, market = one_stock()
    values = stock_features(bars, market, np.array([MIN_HISTORY - 1, 400]))
    assert values.shape == (2, len(FEATURE_NAMES))
    assert np.isfinite(values).all()


def test_style_factors_follow_the_definitions_of_lib_factors():
    bars, market = one_stock()
    i = 380
    p = bars.adj_close
    r = np.concatenate(([np.nan], p[1:] / p[:-1] - 1))
    values = stock_features(bars, market, np.array([i]))
    assert feature(values, "mom_12_1") == pytest.approx(p[i - 21] / p[i - 252] - 1)
    assert feature(values, "rev_1m") == pytest.approx(p[i] / p[i - 21] - 1)
    assert feature(values, "high52") == pytest.approx(p[i] / p[i - 251 : i + 1].max())
    assert feature(values, "vol_63") == pytest.approx(np.std(r[i - 62 : i + 1], ddof=1) * math.sqrt(252))
    x, y = r[i - 251 : i + 1], market[i - 251 : i + 1]
    beta = np.sum((x - x.mean()) * (y - y.mean())) / np.sum((y - y.mean()) ** 2)
    assert feature(values, "beta_252") == pytest.approx(beta)
    residual = (x - x.mean()) - beta * (y - y.mean())
    assert feature(values, "idio_vol_252") == pytest.approx(math.sqrt(np.sum(residual**2) / 250) * math.sqrt(252))


def test_other_features_against_direct_formulas():
    bars, market = one_stock()
    i = 400
    p = bars.adj_close
    r = np.concatenate(([np.nan], p[1:] / p[:-1] - 1))
    values = stock_features(bars, market, np.array([i]))
    window = p[i - 251 : i + 1]
    assert feature(values, "maxdd_252") == pytest.approx(min(window[j] / window[: j + 1].max() - 1 for j in range(252)))
    assert feature(values, "ma_gap_200") == pytest.approx(p[i] / p[i - 199 : i + 1].mean() - 1)
    assert feature(values, "ma200_slope") == pytest.approx(p[i - 199 : i + 1].mean() / p[i - 220 : i - 20].mean() - 1)
    assert feature(values, "trend_sr_126") == pytest.approx(r[i - 125 : i + 1].mean() / r[i - 125 : i + 1].std(ddof=1))
    assert feature(values, "max_ret_21") == pytest.approx(r[i - 20 : i + 1].max())
    dollars = (bars.close * bars.volume)[i - 62 : i + 1]
    assert feature(values, "dollar_volume_63") == pytest.approx(math.log(dollars.mean()))
    assert feature(values, "amihud_63") == pytest.approx(math.log(np.mean(np.abs(r[i - 62 : i + 1]) / dollars)))
    up = r[i - 62 : i + 1] > 0
    assert feature(values, "up_volume_share_63") == pytest.approx(bars.volume[i - 62 : i + 1][up].sum() / bars.volume[i - 62 : i + 1].sum())


def test_no_feature_reads_a_later_bar():
    bars, market = one_stock()
    i = 330
    before = stock_features(bars, market, np.array([i]))
    rng = np.random.default_rng(9)
    shock = np.ones(len(bars))
    shock[i + 1 :] = np.exp(rng.normal(0, 0.2, len(bars) - i - 1))
    altered = Bars(bars.symbol, bars.dates, bars.open * shock, bars.high * shock, bars.low * shock, bars.close * shock, bars.adj_close * shock, bars.volume * shock)
    later_market = market.copy()
    later_market[i + 1 :] = rng.normal(0, 0.05, len(bars) - i - 1)
    after = stock_features(altered, later_market, np.array([i]))
    assert np.array_equal(before, after)


def test_features_do_not_depend_on_the_price_level():
    bars, market = one_stock()
    scaled = Bars(bars.symbol, bars.dates, bars.open * 7, bars.high * 7, bars.low * 7, bars.close * 7, bars.adj_close * 7, bars.volume / 7)
    at = np.array([300, 410])
    assert stock_features(scaled, market, at) == pytest.approx(stock_features(bars, market, at), rel=1e-9, abs=1e-9)


def test_ema_matches_its_recursion():
    x = np.array([1.0, 2.0, 4.0, 3.0, 5.0])
    a = 2 / 4
    expected = [1.0]
    for value in x[1:]:
        expected.append(a * value + (1 - a) * expected[-1])
    assert ema(x, 3) == pytest.approx(expected)


def reference_rsi(prices: np.ndarray, period: int = 14) -> float:
    change = np.diff(prices)
    gains = np.clip(change, 0, None)
    losses = np.clip(-change, 0, None)
    g, l = gains[:period].mean(), losses[:period].mean()
    for k in range(period, change.size):
        g = (g * (period - 1) + gains[k]) / period
        l = (l * (period - 1) + losses[k]) / period
    if l == 0:
        return 100.0 if g > 0 else 50.0
    return 100 - 100 / (1 + g / l)


def test_wilder_rsi_matches_an_independent_loop_and_its_edge_cases():
    rng = np.random.default_rng(12)
    prices = 50 * np.exp(np.cumsum(rng.normal(0, 0.02, 120)))
    rsi = wilder_rsi(prices)
    assert np.isnan(rsi[:14]).all()
    for i in (14, 15, 60, 119):
        assert rsi[i] == pytest.approx(reference_rsi(prices[: i + 1]))
    assert wilder_rsi(np.full(40, 10.0))[-1] == 50.0
    assert wilder_rsi(np.arange(1.0, 41.0))[-1] == 100.0
    assert wilder_rsi(np.arange(41.0, 1.0, -1.0))[-1] == 0.0


def test_wavelet_noise_share_separates_flipping_from_persistent_returns():
    dates = sessions(400)

    def with_returns(log_returns: np.ndarray) -> Bars:
        close = 50 * np.exp(np.cumsum(log_returns))
        return Bars("W", dates, close, close, close, close, close, np.full(400, 1e6))

    flipping = with_returns(np.tile([0.01, -0.01], 200))
    persistent = with_returns(np.repeat([0.01, -0.01], 200))
    market = np.random.default_rng(0).normal(0, 0.01, 400)
    at = np.array([399])
    assert feature(stock_features(flipping, market, at), "wavelet_noise_128") == pytest.approx(1.0)
    assert feature(stock_features(persistent, market, at), "wavelet_noise_128") == pytest.approx(0.0, abs=1e-12)


def test_market_returns_need_consecutive_shared_sessions():
    dates = sessions(6)
    close = np.array([10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
    market = Bars("SPY", dates, close, close, close, close, close, close)
    keep = np.array([0, 1, 3, 4, 5])  # the stock has no bar on the third session
    stock = Bars("A", dates[keep], close[keep], close[keep], close[keep], close[keep], close[keep], close[keep])
    aligned = market_returns_on(stock, market)
    assert np.isnan(aligned[0]) and np.isnan(aligned[2])
    assert aligned[1] == pytest.approx(0.1)
    assert aligned[3] == pytest.approx(14 / 13 - 1)


def test_panel_features_wait_for_enough_history(panel):
    ks = np.array([100, MIN_HISTORY - 2, MIN_HISTORY - 1, 800])
    raw = compute_features(panel, ks)
    assert np.isnan(raw[:2]).all()
    assert np.isfinite(raw[2:]).all()


def test_eligibility_universes_and_exclusions():
    late = make_panel(n_stocks=12, n_sessions=700, seed=5, late=3)
    late.date_added[:] = np.datetime64("1990-01-01", "D")
    late.date_added[5] = late.dates[650]
    ks = np.array([400, 690])
    raw = compute_features(late, ks)
    members = eligibility(late, ks, raw, universe="members", exclude=["S007"], min_price=1.0)
    listed = eligibility(late, ks, raw, universe="listed", exclude=["S007"], min_price=1.0)
    assert not members[:, 7].any() and not listed[:, 7].any()  # excluded share class
    assert not listed[0, :3].any() and listed[1, :3].all()  # listed halfway: no history at the first date
    assert not members[0, 5] and members[1, 5] and listed[0, 5]  # joined the index between the two dates
    with pytest.raises(ValueError):
        eligibility(late, ks, raw, universe="everything", exclude=[], min_price=1.0)


def split_panel(mutate):
    """Twenty-five random walks around 40 dollars; `mutate` replaces some with what Yahoo would serve after a split."""
    rng = np.random.default_rng(3)
    dates = sessions(600)
    market = make_bars("SPY", dates, rng, vol=0.01)
    bars = {f"S{i:02d}": make_bars(f"S{i:02d}", dates, rng, price=40.0) for i in range(25)}
    mutate(bars, dates)
    rows = [Constituent(symbol, symbol, "technology", np.datetime64("1990-01-01", "D")) for symbol in bars]
    return assemble_panel(rows, bars, market=market, extra={}, data_from=str(dates[0]))


def test_the_price_floor_reads_the_close_as_traded_so_a_later_split_changes_nothing_before_it():
    def with_splits(bars, dates):
        # S00 splits 100 for 1 after the last bar: Yahoo divides every price by 100 (about 0.40) and multiplies the
        # volume. On each of these days it traded near 40 dollars.
        a = bars["S00"]
        bars["S00"] = Bars("S00", dates, a.open / 100, a.high / 100, a.low / 100, a.close / 100, a.adj_close / 100, a.volume * 100, a.close)
        # S01 traded near 0.04 and reverse-split 1 for 1000 after the last bar: Yahoo shows about 40. Its bars are the
        # plain panel's, eligible there on every date, so only the close as traded can take it out; the factor of
        # 1000 keeps it far under the floor whatever the walk does.
        b = bars["S01"]
        bars["S01"] = Bars("S01", dates, b.open, b.high, b.low, b.close, b.adj_close, b.volume, b.close / 1000)
        # S02 traded near 2 dollars and split 4 for 1 on session 400: about 0.50 from then on, and Yahoo shows about
        # 0.50 on every day.
        c = make_bars("S02", dates, np.random.default_rng(9), vol=0.002, price=0.5)
        bars["S02"] = Bars("S02", dates, c.open, c.high, c.low, c.close, c.adj_close, c.volume, c.close * np.where(np.arange(dates.size) < 400, 4.0, 1.0))

    ks = np.arange(260, 600, 21)
    plain = split_panel(lambda bars, dates: None)
    changed = split_panel(with_splits)
    raw_plain = compute_features(plain, ks)
    raw_changed = compute_features(changed, ks)
    before = eligibility(plain, ks, raw_plain, universe="listed", exclude=[], min_price=1.0)
    after = eligibility(changed, ks, raw_changed, universe="listed", exclude=[], min_price=1.0)

    assert before[:, :2].all()
    assert after[:, 0].all()  # a split that had not happened yet takes no one out
    assert not after[:, 1].any()  # under a dollar on the day: out, whatever the adjusted close says
    assert after[ks < 400, 2].all() and not after[ks >= 400, 2].any()  # in while it traded at 2 dollars, out at 0.50
    assert (changed.close[ks][:, 2] < 1).all()  # the split-adjusted close alone would have kept it out throughout
    assert (after[:, 3:] == before[:, 3:]).all()
    # The features are pure numbers, so the stock Yahoo rescaled keeps every one of them.
    np.testing.assert_allclose(raw_changed[:, 0], raw_plain[:, 0], rtol=1e-9, atol=1e-12)


def test_a_close_of_exactly_a_dollar_is_on_the_floor_whatever_split_came_later():
    # Yahoo serves the split-adjusted close rounded to six decimals in single precision. Multiplied back by the split
    # factor, a close of 1.00 can read 0.999999: the floor must not turn on that.
    plain = split_panel(lambda bars, dates: None)
    ks = np.arange(260, 600, 21)
    raw = compute_features(plain, ks)
    cases = [(1.00, 3.0), (1.00, 25 / 6), (1.00, 480.0), (1.00, 1.0), (1.00, 0.05), (0.99, 3.0), (0.99, 1.0), (0.9994, 480.0)]
    close, traded = plain.close.copy(), plain.raw_close.copy()
    for column, (price, factor) in enumerate(cases):
        served = float(np.float32(round(price / factor, 6)))
        close[ks, column] = served
        traded[ks, column] = served * factor
    crafted = dataclasses.replace(plain, close=close, raw_close=traded)
    assert (traded[ks[0], :3] < 1.0).all()  # each of the three comes back under a dollar
    eligible = eligibility(crafted, ks, raw, universe="listed", exclude=[], min_price=1.0)
    assert [bool(eligible[:, column].all()) for column in range(len(cases))] == [True, True, True, True, True, False, False, False]
    assert not eligible[:, 5:8].any()
    # Every other stock is as it was.
    assert (eligible[:, len(cases) :] == eligibility(plain, ks, raw, universe="listed", exclude=[], min_price=1.0)[:, len(cases) :]).all()


def test_rank_transform_is_centred_bounded_and_fills_gaps_with_the_middle(panel):
    ks = np.array([400, 800])
    raw = compute_features(panel, ks)
    eligible = eligibility(panel, ks, raw, universe="listed", exclude=[], min_price=1.0)
    eligible[0, 0] = False
    raw[1, 3, 0] = np.nan
    ranked = rank_transform(raw, eligible)
    assert np.isnan(ranked[0, 0]).all()
    assert ranked[1, 3, 0] == 0.0
    inside = ranked[0, eligible[0]]
    assert np.abs(inside).max() < 0.5
    assert inside.mean(axis=0) == pytest.approx(np.zeros(len(FEATURE_NAMES)), abs=1e-12)
    n = int(eligible[0].sum())
    assert sorted(np.round((inside[:, 0] + 0.5) * n + 0.5).astype(int).tolist()) == list(range(1, n + 1))


def test_composite_is_the_mean_of_the_signed_z_scores(panel):
    ks = np.array([500])
    raw = compute_features(panel, ks)
    eligible = eligibility(panel, ks, raw, universe="listed", exclude=[], min_price=1.0)
    score = composite_score(raw, eligible)[0]
    expected = np.zeros(panel.n_stocks)
    for name, direction in STYLE_FACTORS.items():
        values = direction * raw[0, :, FEATURE_INDEX[name]]
        expected += (values - values.mean()) / values.std(ddof=1) / len(STYLE_FACTORS)
    assert score == pytest.approx(expected)
