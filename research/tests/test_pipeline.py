"""Labels, the purged walk-forward, the tests of a ranking and the gate."""

import numpy as np
import pytest

from mlrank.evaluate import Context, ex_post_winners, gate, hindsight, paired_difference, signal_dates, summarize
from mlrank.features import composite_score, compute_features, eligibility, rank_transform
from mlrank.labels import excess_returns, forward_returns, market_forward_returns, rank_labels
from mlrank.models import LgbmSpec, RidgeSpec, build_specs
from mlrank.stats import spearman
from mlrank.walkforward import fit_live, purged_train_dates, walk_forward

STEP = 21


def test_forward_return_buys_the_next_open_and_sells_the_close_h_sessions_on(panel):
    ks = np.array([300, 400, panel.n_sessions - 10])
    returns = forward_returns(panel, ks, 21)
    i = 4
    assert returns[0, i] == pytest.approx(panel.adj_close[321, i] / panel.adj_open[301, i] - 1)
    assert np.isnan(returns[2]).all()  # the label window runs past the data
    market = market_forward_returns(panel, ks, 21)
    assert market[1] == pytest.approx(panel.market.adj_close[421] / panel.market.adj_open[401] - 1)


def test_forward_return_is_blind_to_the_signal_session_itself(panel):
    ks = np.array([300])
    before = forward_returns(panel, ks, 5)
    panel.adj_close[300] *= 3  # the close the signal was computed from is not a fill price
    panel.adj_open[300] *= 3
    after = forward_returns(panel, ks, 5)
    panel.adj_close[300] /= 3
    panel.adj_open[300] /= 3
    assert np.array_equal(before, after)


def test_excess_returns_are_centred_on_the_cross_section_and_ranked():
    returns = np.array([[0.1, 0.2, np.nan, 0.6, -0.1], [0.1, 0.2, 0.3, np.nan, np.nan]])
    eligible = np.array([[True, True, True, True, False], [True, True, True, True, True]])
    excess = excess_returns(returns, eligible, min_stocks=3)
    assert excess[0, [0, 1, 3]] == pytest.approx([-0.2, -0.1, 0.3])
    assert np.isnan(excess[0, [2, 4]]).all()
    labels = rank_labels(excess)
    assert labels[0, [0, 1, 3]] == pytest.approx([-1 / 3, 0.0, 1 / 3])
    assert np.isnan(excess_returns(returns, eligible, min_stocks=4)).all()


def test_purge_keeps_only_labels_that_have_closed():
    grid_k = np.arange(0, 21 * 20, 21)
    assert purged_train_dates(grid_k, int(grid_k[10]), 21, before=10).tolist() == list(range(10))  # exit at the refit close
    assert purged_train_dates(grid_k, int(grid_k[10]), 63, before=10).tolist() == list(range(8))
    assert purged_train_dates(grid_k, int(grid_k[10]) + 5, 63).tolist() == list(range(8))


class SpySpec:
    """Records which grid dates each fit saw; the last feature column carries the date index."""

    name = "spy"

    def __init__(self):
        self.paths: list[set[int]] = []
        self.finals: list[set[int]] = []

    def candidates(self):
        return (1,)

    def fit_path(self, x, y):
        self.paths.append({int(v) for v in np.unique(x[:, -1])})
        return None

    def predict_path(self, path, x, candidate):
        return x[:, 0]

    def fit_final(self, x, y, candidate):
        self.finals.append({int(v) for v in np.unique(x[:, -1])})
        return None

    def predict_final(self, model, x):
        return x[:, 0]


def synthetic_problem(dates: int = 90, stocks: int = 60, signal: float = 0.3, seed: int = 0):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(dates, stocks, 4))
    x[:, :, -1] = np.arange(dates)[:, None]
    y = signal * x[:, :, 0] + rng.normal(size=(dates, stocks))
    eligible = np.ones((dates, stocks), dtype=bool)
    eligible[:, 0] = False
    return x, y, eligible, np.arange(dates) * STEP


@pytest.mark.parametrize("h", [21, 63, 126])
def test_walk_forward_never_trains_on_an_open_label_or_on_the_dates_it_predicts(h):
    x, y, eligible, grid_k = synthetic_problem()
    y[grid_k + h > grid_k[-1]] = np.nan  # labels the data cannot hold yet
    spy = SpySpec()
    result = walk_forward(spy, x, y, eligible, grid_k, h, first=40, refit_every=12, min_train_dates=20, inner_validation_dates=10)
    stride = h // STEP
    for refit, final, path in zip(result.refits, spy.finals, spy.paths):
        r = refit.grid_index
        assert max(final) + stride <= r  # every training label closed by the refit session
        validation = sorted(final)[-10:]
        assert max(path) + stride <= validation[0]  # the inner fit is purged against its own validation slice
        assert path.isdisjoint(validation)
    assert np.isnan(result.predictions[:40]).all()
    assert np.isfinite(result.predictions[40:, 1:]).all()
    assert np.isnan(result.predictions[:, 0]).all()  # never eligible, never predicted


def mean_ic(pred, y, dates):
    return float(np.mean([spearman(pred[d][np.isfinite(pred[d])], y[d][np.isfinite(pred[d])]) for d in dates]))


def test_models_find_a_planted_signal_and_nothing_in_shuffled_labels():
    x, y, eligible, grid_k = synthetic_problem(dates=110, stocks=120, signal=0.3, seed=3)
    specs = [RidgeSpec(alphas=(1.0, 100.0)), LgbmSpec(params={"learning_rate": 0.1, "num_leaves": 4, "min_data_in_leaf": 50}, rounds=(20, 60), seeds=(1, 2), threads=1)]
    settings = dict(first=60, refit_every=12, min_train_dates=30, inner_validation_dates=12)
    rng = np.random.default_rng(8)
    shuffled = y.copy()
    for d in range(y.shape[0]):
        shuffled[d] = rng.permutation(shuffled[d])
    for spec in specs:
        found = walk_forward(spec, x[:, :, :3], y, eligible, grid_k, 21, **settings)
        assert mean_ic(found.predictions, y, range(60, 110)) > 0.2
        # Labels shuffled within each date carry nothing to learn, so out of sample the predictions must not rank
        # them either: an IC here could only come from a label leaking into the fit that predicts it.
        placebo = walk_forward(spec, x[:, :, :3], shuffled, eligible, grid_k, 21, **settings)
        assert abs(mean_ic(placebo.predictions, shuffled, range(60, 110))) < 0.04


def test_lightgbm_fits_are_reproducible():
    x, y, eligible, grid_k = synthetic_problem(dates=70, stocks=80, seed=5)
    spec = LgbmSpec(params={"learning_rate": 0.1, "num_leaves": 4, "min_data_in_leaf": 40, "bagging_fraction": 0.7, "bagging_freq": 1, "feature_fraction": 0.7}, rounds=(10, 30), seeds=(1, 2), threads=2)
    settings = dict(first=50, refit_every=10, min_train_dates=30, inner_validation_dates=10)
    a = walk_forward(spec, x[:, :, :3], y, eligible, grid_k, 21, **settings)
    b = walk_forward(spec, x[:, :, :3], y, eligible, grid_k, 21, **settings)
    assert np.array_equal(a.predictions, b.predictions, equal_nan=True)


def test_live_model_uses_every_closed_label():
    x, y, eligible, grid_k = synthetic_problem(dates=60, stocks=50)
    y[grid_k + 63 > grid_k[-1] + 10] = np.nan
    live = fit_live(RidgeSpec(alphas=(1.0, 10.0)), x[:, :, :3], y, eligible, grid_k, 63, k_now=int(grid_k[-1]) + 10, inner_validation_dates=10)
    assert live.last_label_session <= grid_k[-1] + 10
    assert live.train_dates == int((grid_k + 63 <= grid_k[-1] + 10).sum())
    assert live.chosen in (1.0, 10.0)


def test_specs_come_from_the_config_block():
    specs = build_specs({"ridge": {"alphas": [10, 1000]}, "lgbm": {"params": {"num_leaves": 8}, "rounds": [100, 50], "seeds": [3, 4], "threads": 2}})
    assert specs["ridge"].candidates() == (1000.0, 10.0)
    assert specs["lgbm"].candidates() == (50, 100)
    assert specs["lgbm"].threads == 2


# ---------------------------------------------------------------------------
# Tests of a ranking
# ---------------------------------------------------------------------------


def context(dates: int = 120, stocks: int = 100, h: int = 63, signal: float = 0.1, seed: int = 1):
    rng = np.random.default_rng(seed)
    pred = rng.normal(size=(dates, stocks))
    excess = signal * pred + rng.normal(size=(dates, stocks))
    excess -= excess.mean(axis=1, keepdims=True)
    grid_k = np.arange(dates) * STEP
    grid_dates = np.busday_offset(np.datetime64("2006-01-02", "D"), grid_k, roll="forward")
    ctx = Context(
        dates=grid_dates,
        grid_k=grid_k,
        eligible=np.ones((dates, stocks), dtype=bool),
        excess=excess,
        excess_beta=excess,
        sectors=np.array(["a", "b", "c", "d"])[np.arange(stocks) % 4],
        h=h,
        step=STEP,
        min_stocks=20,
        cost=0.001,
        winners=np.zeros(stocks, dtype=bool),
    )
    return pred, ctx, {"from": str(grid_dates[0]), "to": str(grid_dates[-1])}


def test_signal_dates_do_not_overlap():
    _, ctx, window = context()
    assert signal_dates(ctx, window, 0).tolist() == list(range(0, 120, 3))
    assert signal_dates(ctx, window, 2).tolist() == list(range(2, 120, 3))
    assert signal_dates(ctx, window, None).size == 120


def test_summary_recovers_a_planted_ic_and_reports_every_statistic():
    pred, ctx, window = context(signal=0.1)
    half = str(ctx.dates[60])
    row = summarize(pred, ctx, window, [{"from": window["from"], "to": str(ctx.dates[59])}, {"from": half, "to": window["to"]}])
    assert row["dates"] == 40
    assert 0.06 < row["ic"] < 0.14  # rank IC of a correlation of about 0.1
    assert row["t"] > 3 and row["p"] < 0.01
    assert row["signs"] == [1, 1]
    assert row["spread"] > 0 and row["topExcess"] > 0
    assert row["allDates"]["dates"] == 120
    assert row["phaseT"][0] <= row["t"] <= row["phaseT"][1]
    assert 0.6 < row["turnover"] <= 1.0  # a fresh random ranking each date replaces about four fifths of the top
    assert row["netTopExcessAnnual"] == pytest.approx((row["topExcess"] - 2 * 0.001 * row["turnover"]) * 4)
    assert row["sectorNeutralIc"] == pytest.approx(row["ic"], abs=0.02)
    assert row["betaAdjustedIc"] == pytest.approx(row["ic"])
    assert row["stocksPerDate"] == 100


def test_summary_of_noise_is_not_significant():
    pred, ctx, window = context(signal=0.0, seed=4)
    row = summarize(pred, ctx, window, [])
    assert abs(row["ic"]) < 0.03 and row["p"] > 0.05


def test_paired_difference_compares_two_models_on_the_same_dates():
    pred, ctx, window = context(signal=0.15)
    noise = np.random.default_rng(2).normal(size=pred.shape)
    better = paired_difference(pred, noise, ctx, window)
    assert better["dates"] == 40 and better["difference"] > 0.05 and better["t"] > 2
    assert paired_difference(pred, pred, ctx, window)["difference"] == 0.0


def test_gate_passes_only_when_every_condition_holds():
    good = {"ic": 0.04, "p": 0.01, "signs": [1, 1, 1]}
    ahead = {"difference": 0.01}
    assert gate(good, ahead, {"ic": 0.02}, 0.05, True)["verdict"] == "pass"
    assert gate(good, ahead, None, 0.05, True)["verdict"] == "inconclusive"  # the holdout is still blind
    assert gate(good, ahead, {"ic": -0.01}, 0.05, True)["verdict"] == "inconclusive"
    assert gate({**good, "signs": [1, -1, 1]}, ahead, {"ic": 0.02}, 0.05, True)["verdict"] == "inconclusive"
    assert gate({**good, "p": 0.2}, ahead, {"ic": 0.02}, 0.05, True)["verdict"] == "inconclusive"
    assert gate(good, {"difference": -0.01}, {"ic": 0.02}, 0.05, True)["verdict"] == "inconclusive"
    assert gate({"ic": -0.04, "p": 0.01, "signs": [-1, -1, -1]}, ahead, {"ic": -0.02}, 0.05, True)["verdict"] == "inverse"
    conditions = gate(good, ahead, None, 0.05, True)["conditions"]
    assert conditions == {"significant": True, "sameSignEverySubperiod": True, "notBelowComposite": True, "holdoutPositive": None}


def test_a_pass_is_adopted_only_on_a_point_in_time_universe():
    good = {"ic": 0.04, "p": 0.01, "signs": [1, 1, 1]}
    full = gate(good, {"difference": 0.01}, {"ic": 0.02}, 0.05, True)
    assert full["adopted"] is True and full["blockedBy"] is None
    survivors = gate(good, {"difference": 0.01}, {"ic": 0.02}, 0.05, False)
    assert survivors["verdict"] == "pass" and survivors["adopted"] is False and survivors["blockedBy"] == "survivor_universe"
    failed = gate({**good, "p": 0.3}, {"difference": 0.01}, {"ic": 0.02}, 0.05, False)
    assert failed["adopted"] is False and failed["blockedBy"] is None  # nothing to block


def test_diagnostics_describe_what_a_score_buys():
    from mlrank.diagnostics import CHARACTERISTICS, feature_ics, prediction_tilt, size_terciles
    from mlrank.features import FEATURE_INDEX, FEATURE_NAMES

    pred, ctx, window = context(dates=60, stocks=120, signal=0.2)
    rng = np.random.default_rng(6)
    raw = rng.normal(size=(60, 120, len(FEATURE_NAMES)))
    raw[:, :, FEATURE_INDEX["vol_252"]] = pred + 0.5 * rng.normal(size=pred.shape)  # the score follows volatility
    raw[:, :, FEATURE_INDEX["dollar_volume_63"]] = np.arange(120)[None, :]
    tilt = {row["feature"]: row["correlation"] for row in prediction_tilt(pred, raw, ctx, window)}
    assert set(tilt) == set(CHARACTERISTICS)
    assert tilt["vol_252"] > 0.8 and abs(tilt["beta_252"]) < 0.1
    ics = {row["feature"]: row for row in feature_ics(raw, ctx, window)}
    assert ics["vol_252"]["ic"] > 0.1 and ics["vol_252"]["expected"] == -1 and ics["vol_252"]["dates"] == 20
    thirds = size_terciles(pred, raw, ctx, window)
    assert [row["tercile"] for row in thirds] == [1, 2, 3] and all(row["stocks"] == 40 for row in thirds)
    assert all(row["ic"] > 0.1 for row in thirds)


def test_ex_post_winners_are_the_best_annualized_returns(panel):
    candidates = np.ones(panel.n_stocks, dtype=bool)
    winners = ex_post_winners(panel, 300, 880, 0.1, candidates)
    assert winners.sum() == 4
    growth = panel.adj_close[880] / panel.adj_close[300]
    assert set(np.flatnonzero(winners)) == set(np.argsort(-growth)[:4])


def test_hindsight_compares_the_universe_with_the_funds(panel):
    ks = np.arange(260, 880, STEP)
    raw = compute_features(panel, ks)
    eligible = eligibility(panel, ks, raw, universe="listed", exclude=[], min_price=1.0)
    rows = hindsight(panel, ks, {"members": eligible}, [{"from": str(panel.dates[300]), "to": str(panel.dates[800])}], "SPY", "RSP")
    market = (panel.market.adj_close[800] / panel.market.adj_close[300]) ** (252 / 500) - 1
    assert rows[0]["market"] == pytest.approx(market)
    assert rows[0]["equalWeight"] == pytest.approx(market)
    daily = panel.adj_close[301:801] / panel.adj_close[300:800] - 1
    assert rows[0]["members"] == pytest.approx(np.prod(1 + daily.mean(axis=1)) ** (252 / 500) - 1)


def test_the_whole_chain_finds_momentum_where_it_was_planted(momentum_panel):
    panel = momentum_panel
    ks = np.arange(260, panel.n_sessions, STEP)
    raw = compute_features(panel, ks)
    eligible = eligibility(panel, ks, raw, universe="members", exclude=[], min_price=1.0)
    x = rank_transform(raw, eligible)
    excess = excess_returns(forward_returns(panel, ks, 63), eligible, min_stocks=20)
    y = rank_labels(excess)
    spec = LgbmSpec(params={"learning_rate": 0.1, "num_leaves": 4, "min_data_in_leaf": 60}, rounds=(20, 60), seeds=(1,), threads=1)
    result = walk_forward(spec, x, y, eligible, ks, 63, first=50, refit_every=12, min_train_dates=30, inner_validation_dates=12)
    ctx = Context(panel.dates[ks], ks, eligible, excess, excess, panel.sectors, 63, STEP, 20, 0.001, np.zeros(panel.n_stocks, dtype=bool))
    window = {"from": str(panel.dates[ks[50]]), "to": str(panel.dates[-1])}
    learned = summarize(result.predictions, ctx, window, [])
    baseline = summarize(composite_score(raw, eligible), ctx, window, [])
    assert learned["ic"] > 0.05 and learned["t"] > 2
    assert learned["dates"] == baseline["dates"]
