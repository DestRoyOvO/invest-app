"""Cache parsing, integrity checks, the basket, the long-horizon risk study and the fund windows."""

import json

import numpy as np
import pytest

from mlrank.core import deepest_drawdown, fund_history, window_outcomes
from mlrank.data import Bars, Constituent, assemble_panel, build_panel, check_integrity, data_hash, load_bars, parse_bars
from mlrank.features import FEATURE_INDEX, compute_features, eligibility
from mlrank.portfolio import basket_study, path_stats, pick, run_basket
from mlrank.risk import calibrate, forecast_volatility, max_drawdown, profile
from tests.conftest import make_bars, make_panel, sessions

DAY = 86_400_000


def cache_rows(n: int = 5):
    return [{"t": (10_000 + k) * DAY, "o": 10.0 + k, "h": 11.0 + k, "l": 9.0 + k, "c": 10.5 + k, "adjClose": 10.0 + k, "v": 1000 + k} for k in range(n)]


def test_parse_bars_cleans_like_the_app():
    rows = cache_rows()
    rows.append({**rows[2], "c": 99.0})  # a repeated session: the last row wins
    rows.append({"t": 10_010 * DAY, "o": 1, "h": 1, "l": 1, "c": 0, "adjClose": 0, "v": 5})  # no price
    rows.append({"t": 10_011 * DAY, "o": 5, "h": 6, "l": 4, "c": 5, "adjClose": None, "v": None})  # no adjustment, no volume
    shuffled = [rows[6], rows[7], rows[3], rows[4], rows[0], rows[1], rows[2], rows[5]]  # out of order; the repeat stays after its original
    bars = parse_bars("X", shuffled)
    assert len(bars) == 6
    assert (np.diff(bars.dates.astype(int)) > 0).all()
    assert bars.close[2] == 99.0
    assert bars.adj_close[-1] == 5.0 and np.isnan(bars.volume[-1])
    cut = parse_bars("X", rows, np.datetime64(10_003, "D"))
    assert len(cut) == 4
    assert bars.adj_open[0] == pytest.approx(10.0 * (10.0 / 10.5))


def test_load_bars_refuses_a_file_that_names_another_symbol(tmp_path):
    (tmp_path / "AAPL.json").write_text(json.dumps({"symbol": "ABBV", "fetchedAt": "x", "from": "x", "bars": cache_rows()}))
    with pytest.raises(ValueError, match="holds 'ABBV', not 'AAPL'"):
        load_bars(tmp_path, "AAPL")


def test_load_bars_refuses_a_file_without_split_events(tmp_path):
    file = {"symbol": "AAPL", "fetchedAt": "x", "from": "x", "bars": cache_rows()}
    (tmp_path / "AAPL.json").write_text(json.dumps(file))
    with pytest.raises(ValueError, match="has no split events"):
        load_bars(tmp_path, "AAPL")
    (tmp_path / "AAPL.json").write_text(json.dumps({**file, "splits": []}))
    bars = load_bars(tmp_path, "AAPL")
    assert (bars.raw_close == bars.close).all()
    (tmp_path / "AAPL.json").write_text(json.dumps({**file, "splits": [{"t": 10_002 * DAY, "numerator": 2, "denominator": 1, "ratio": "2:1"}]}))
    assert (load_bars(tmp_path, "AAPL").raw_close / bars.close).tolist() == [2.0, 2.0, 1.0, 1.0, 1.0]
    # The cut at `to` drops bars, never split events: the prices before it are adjusted for the later split.
    cut = load_bars(tmp_path, "AAPL", np.datetime64(10_001, "D"))
    assert (cut.raw_close / cut.close).tolist() == [2.0, 2.0]
    # A list that is not a list is no list.
    (tmp_path / "AAPL.json").write_text(json.dumps({**file, "splits": None}))
    with pytest.raises(ValueError, match="has no split events"):
        load_bars(tmp_path, "AAPL")


def test_build_panel_takes_the_split_events_of_the_cache_into_the_panel(tmp_path):
    # The path of the study: cache files -> build_panel. X split 4 for 1 on session 10_005 and 20 for 1 after the last
    # bar; Y lists on session 10_003 and split 1 for 5 on session 10_006.
    events = {
        "SPY": [],
        "X": [{"t": 10_005 * DAY, "numerator": 4, "denominator": 1, "ratio": "4:1"}, {"t": 10_020 * DAY, "numerator": 20, "denominator": 1, "ratio": "20:1"}],
        "Y": [{"t": 10_006 * DAY, "numerator": 1, "denominator": 5, "ratio": "1:5"}],
    }
    for symbol, splits in events.items():
        rows = cache_rows(8)[3:] if symbol == "Y" else cache_rows(8)
        (tmp_path / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "fetchedAt": "x", "from": "x", "bars": rows, "splits": splits}))
    day = lambda k: str(np.datetime64(k, "D"))  # noqa: E731
    constituents = [Constituent(symbol, symbol, "technology", np.datetime64("1990-01-01", "D")) for symbol in ("X", "Y")]
    # The panel starts after the first two bars and is cut before the last one, so both ends of the files are trimmed.
    panel = build_panel(constituents, tmp_path, market="SPY", extra=[], data_from=day(10_002), data_to=day(10_006))
    assert [str(d) for d in panel.dates] == [day(k) for k in range(10_002, 10_007)]
    assert (panel.raw_close[:, 0] / panel.close[:, 0]).tolist() == [80.0, 80.0, 80.0, 20.0, 20.0]
    assert (panel.bars[0].raw_close / panel.bars[0].close).tolist() == [80.0, 80.0, 80.0, 20.0, 20.0]
    # A stock with fewer sessions than the calendar: no price before it lists, its own factor from then on.
    assert np.isnan(panel.raw_close[0, 1]) and np.isnan(panel.close[0, 1])
    assert (panel.raw_close[1:, 1] / panel.close[1:, 1]).tolist() == pytest.approx([0.2, 0.2, 0.2, 1.0])
    stats = check_integrity(panel).stats
    assert (stats["splitEvents"], stats["symbolsWithSplits"], stats["unadjustedSplits"]) == (2, 2, 0)


def test_the_close_as_traded_multiplies_every_later_split_back():
    rows = cache_rows(8)  # sessions 10_000 to 10_007
    splits = [
        {"t": 10_003 * DAY, "numerator": 4, "denominator": 1, "ratio": "4:1"},
        {"t": 10_006 * DAY, "numerator": 1, "denominator": 10, "ratio": "1:10"},  # a reverse split
        {"t": 10_020 * DAY, "numerator": 2, "denominator": 1, "ratio": "2:1"},  # after the last bar: the prices are adjusted for it all the same
        {"t": 9_990 * DAY, "numerator": 3, "denominator": 1, "ratio": "3:1"},  # before the first bar: nothing to undo
    ]
    bars = parse_bars("X", rows, splits=splits)
    assert (bars.raw_close / bars.close).tolist() == pytest.approx([0.8, 0.8, 0.8, 0.2, 0.2, 0.2, 2.0, 2.0])
    # Cutting the bars at a date does not cut the splits: the prices before the cut are adjusted for the later ones.
    cut = parse_bars("X", rows, np.datetime64(10_004, "D"), splits)
    assert (cut.raw_close / cut.close).tolist() == pytest.approx([0.8, 0.8, 0.8, 0.2, 0.2])
    tail = bars.take(bars.dates >= np.datetime64(10_005, "D"))
    assert (tail.raw_close / tail.close).tolist() == pytest.approx([0.2, 2.0, 2.0]) and tail.symbol == "X" and len(tail) == 3
    # An event dated on a day without a bar (NVDA's of 2001-09-12, when the market was shut) still counts for every
    # session before it.
    gapped = [row for row in rows if row["t"] not in (10_003 * DAY, 10_004 * DAY)]  # 10_000 to 10_002, 10_005 to 10_007
    hole = parse_bars("X", gapped, splits=[{"t": 10_004 * DAY, "numerator": 2, "denominator": 1, "ratio": "2:1"}])
    assert (hole.raw_close / hole.close).tolist() == [2.0, 2.0, 2.0, 1.0, 1.0, 1.0]
    # Without events the close as traded is the close itself.
    assert (parse_bars("X", rows).raw_close == parse_bars("X", rows).close).all()
    # An event that is not a ratio stops the run with its own message, whichever number is off.
    for numerator, denominator in ((0, 1), (4, 0), (0, 0), (-4, -1), (None, 1), (4, None), (float("nan"), 1), (float("inf"), 1), (True, 1)):
        with pytest.raises(ValueError, match="cannot be applied"):
            parse_bars("X", rows, splits=[{"t": 10_003 * DAY, "numerator": numerator, "denominator": denominator}])


def test_integrity_passes_clean_data_and_data_hash_is_stable(panel):
    report = check_integrity(panel)
    assert report.ok and report.stats["symbols"] == panel.n_stocks and report.stats["symbolsWithGaps"] == 0
    assert data_hash(panel) == data_hash(panel) and len(data_hash(panel)) == 12


def corrupted_panel(mutate):
    rng = np.random.default_rng(21)
    dates = sessions(700)
    market = make_bars("SPY", dates, rng, vol=0.01)
    bars = {f"S{i}": make_bars(f"S{i}", dates, rng) for i in range(6)}
    mutate(bars, dates)
    rows = [Constituent(symbol, symbol, "technology", np.datetime64("1990-01-01", "D")) for symbol in bars]
    return assemble_panel(rows, bars, market=market, extra={}, data_from=str(dates[0]))


def renamed(bars: Bars, symbol: str) -> Bars:
    return Bars(symbol, bars.dates, bars.open, bars.high, bars.low, bars.close, bars.adj_close, bars.volume)


def test_integrity_catches_one_ticker_stored_under_two_names():
    report = check_integrity(corrupted_panel(lambda bars, dates: bars.update(S1=renamed(bars["S0"], "S1"))))
    assert any("S1 and S0 hold the same last 250 closes" in problem for problem in report.problems)


def test_integrity_catches_near_duplicates_unless_declared():
    def clone(bars, dates):
        source = bars["S2"]
        wobble = 1 + np.random.default_rng(1).normal(0, 1e-4, dates.size)
        bars["S3"] = Bars("S3", dates, source.open * wobble, source.high * 1.01, source.low * 0.99, source.close * wobble, source.adj_close * wobble, source.volume)

    assert any("S2 and S3 move as one series" in problem for problem in check_integrity(corrupted_panel(clone)).problems)
    assert check_integrity(corrupted_panel(clone), share_class_pairs=[["S3", "S2"]]).ok


def test_integrity_catches_a_stale_download_and_missing_sessions():
    def stale(bars, dates):
        s = bars["S4"]
        bars["S4"] = Bars("S4", *(getattr(s, name)[:-3] for name in ("dates", "open", "high", "low", "close", "adj_close", "volume")))

    assert any("do not end on the market's last session" in problem and "S4" in problem for problem in check_integrity(corrupted_panel(stale)).problems)

    def gaps(bars, dates):
        s = bars["S5"]
        keep = np.ones(dates.size, dtype=bool)
        keep[100:160] = False
        bars["S5"] = Bars("S5", *(getattr(s, name)[keep] for name in ("dates", "open", "high", "low", "close", "adj_close", "volume")))

    assert any("Sessions missing: S5" in problem for problem in check_integrity(corrupted_panel(gaps)).problems)


def moved(bars: Bars, k: int, move: float, split: float, *, adjusted: bool = True, symbol: str | None = None) -> Bars:
    """`bars` with a split of `split` for 1 listed on session k, on which the served close moves by exactly `move`
    (0.7: it falls 30%). Adjusted as it should be, the close as traded is the served close times `split` before the
    session; left unadjusted, the served prices themselves step down by `split` there, on top of the move."""
    after = np.arange(bars.dates.size) >= k
    scale = np.where(after, move / (bars.close[k] / bars.close[k - 1]), 1.0)
    if not adjusted:
        scale = scale * np.where(after, 1.0, split)
    served = bars.close * scale
    return Bars(symbol or bars.symbol, bars.dates, bars.open * scale, bars.high * scale, bars.low * scale, served, bars.adj_close * scale, bars.volume, served * np.where(after, 1.0, split))


def test_integrity_counts_splits_and_lists_the_ones_the_prices_are_not_adjusted_for():
    def splits(bars, dates):
        before = np.arange(dates.size) < 300
        factor = np.where(before, 4.0, 1.0)
        # S0 split 4 for 1 on session 300 and 2 for 1 on session 500, adjusted as it should be: a smooth close, an
        # as-traded close that steps twice. Two events in one symbol.
        a = bars["S0"]
        bars["S0"] = Bars("S0", dates, a.open, a.high, a.low, a.close, a.adj_close, a.volume, a.close * factor * np.where(np.arange(dates.size) < 500, 2.0, 1.0))
        # S1 lists the 4 for 1, but its prices before it were left as they traded.
        b = bars["S1"]
        bars["S1"] = Bars("S1", dates, b.open * factor, b.high * factor, b.low * factor, b.close * factor, b.adj_close * factor, b.volume, b.close * factor * factor)
        # S2 was broken up on the day of a 1-for-2 reverse split: the adjusted close halves there, and an unadjusted
        # one would have doubled. The event is applied as it should be.
        bars["S2"] = moved(bars["S2"], 300, 0.5, 0.5)
        # S3: an 11-for-10 stock dividend, adjusted, on a day the close happens to fall 9%, as much as the ratio. A
        # move of that size is an ordinary session, so it is not listed.
        bars["S3"] = moved(bars["S3"], 300, 1 / 1.1, 1.1)
        # S4: a 10 for 1, adjusted, on a day the close fell 30%: far from the 90% unadjusted prices would fall.
        bars["S4"] = moved(bars["S4"], 300, 0.7, 10.0)
        # S5: a 6 for 5 its prices were left unadjusted for. The move test cannot see a ratio within 1.3.
        bars["S5"] = moved(bars["S5"], 300, 1.0, 1.2, adjusted=False)
        # T1 and T2: a ratio next to 1, adjusted, on a day the close moved by a third the same way. Not listed either.
        bars["T1"] = moved(make_bars("T1", dates, np.random.default_rng(31)), 300, 0.7, 1.004)
        bars["T2"] = moved(make_bars("T2", dates, np.random.default_rng(32)), 300, 1.4, 0.99)

    dates = sessions(700)
    report = check_integrity(corrupted_panel(splits))
    assert report.ok
    assert (report.stats["splitEvents"], report.stats["symbolsWithSplits"], report.stats["unadjustedSplits"]) == (9, 8, 1)
    assert [warning for warning in report.warnings if "unadjusted" in warning] == [f"1 split events the prices look unadjusted for: S1 {dates[300]} (4 for 1)"]
    clean = check_integrity(corrupted_panel(lambda bars, dates: None))
    assert (clean.stats["splitEvents"], clean.stats["unadjustedSplits"]) == (0, 0)


def test_integrity_lists_symbols_whose_closes_are_scaled_for_an_event_no_split_is_listed_for():
    def cents(bars, dates):
        for name in ("S0", "S1", "S2"):
            s = bars[name]
            bars[name] = Bars(name, dates, *(np.round(series, 2) for series in (s.open, s.high, s.low, s.close, s.adj_close)), s.volume)
        # S1: everything before session 500 divided by 1.304 for a spin-off, and no event listed (as Yahoo serves HWM).
        s = bars["S1"]
        scale = np.where(np.arange(dates.size) < 500, 1 / 1.304, 1.0)
        bars["S1"] = Bars("S1", dates, s.open * scale, s.high * scale, s.low * scale, s.close * scale, s.adj_close * scale, s.volume)
        # S2: a 5 for 4 listed on session 500 that the prices were never adjusted for; the move test cannot see it.
        t = bars["S2"]
        bars["S2"] = Bars("S2", dates, t.open, t.high, t.low, t.close, t.adj_close, t.volume, t.close * np.where(np.arange(dates.size) < 500, 1.25, 1.0))

    dates = sessions(700)
    decimal = int(np.searchsorted(dates, np.datetime64("2001-04-10", "D")))
    report = check_integrity(corrupted_panel(cents))
    listed = {item["symbol"]: item for item in report.stats["offGridSymbols"]}
    assert report.ok and report.stats["unadjustedSplits"] == 0
    assert "S0" not in listed  # whole cents throughout
    # From decimal prices to the event most sessions are off the grid: a few land on it by chance, and a whole-cent
    # price times 5/4 lands on a half cent whenever its cents are even.
    for symbol, least in (("S1", 0.75), ("S2", 0.35)):
        assert least * (500 - decimal) < listed[symbol]["sessions"] <= 500 - decimal
        assert str(dates[480]) < listed[symbol]["to"] <= str(dates[499])
        assert listed[symbol]["lowest"] > 1
    assert any(f"{len(listed)} symbols whose closes are off the cent grid" in warning and "S1 on " in warning for warning in report.warnings)
    # Sessions before decimal prices are not judged: sixteenths are not cents.
    early = corrupted_panel(lambda bars, dates: bars.update({name: bars[name].take(dates < np.datetime64("2001-04-10", "D")) for name in bars}))
    assert check_integrity(early).stats["offGridSymbols"] == []


def test_data_hash_sees_the_split_events_and_every_series():
    def one_split(bars, dates):
        s = bars["S0"]
        bars["S0"] = Bars("S0", dates, s.open, s.high, s.low, s.close, s.adj_close, s.volume, s.close * 2.0)

    def one_high(bars, dates):
        s = bars["S0"]
        high = s.high.copy()
        high[10] *= 1.01  # the money-flow feature reads highs and lows
        bars["S0"] = Bars("S0", dates, s.open, high, s.low, s.close, s.adj_close, s.volume)

    plain = data_hash(corrupted_panel(lambda bars, dates: None))
    assert data_hash(corrupted_panel(one_split)) != plain
    assert data_hash(corrupted_panel(one_high)) != plain


# ---------------------------------------------------------------------------
# Basket
# ---------------------------------------------------------------------------


def test_pick_takes_the_best_within_the_sector_cap():
    pred = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4, np.nan, 0.95])
    eligible = np.array([True, True, True, True, True, True, True, False])
    sectors = np.array(["a", "a", "a", "b", "b", "c", "c", "c"])
    assert pick(pred, eligible, sectors, size=4, max_per_sector=2).tolist() == [0, 1, 3, 4]
    assert pick(pred, eligible, sectors, size=10, max_per_sector=1).tolist() == [0, 3, 5]


def test_basket_of_everything_is_the_universe_and_costs_only_subtract(panel):
    sessions_ = np.array([300, 363, 426, 489])
    everyone = np.arange(panel.n_stocks)
    free = run_basket(panel, sessions_, lambda j: everyone, 0.0)
    assert free.period_returns[0] == pytest.approx((panel.adj_open[364] / panel.adj_open[301]).mean() - 1)
    assert free.sessions.tolist() == list(range(301, 490))
    assert free.equity[62] == pytest.approx((panel.adj_close[363] / panel.adj_open[301]).mean())
    assert free.turnovers.tolist() == [1.0, 0.0, 0.0]
    charged = run_basket(panel, sessions_, lambda j: everyone, 0.001)
    assert charged.period_returns[0] == pytest.approx((1 + free.period_returns[0]) * 0.999 - 1)
    assert charged.period_returns[1] == pytest.approx(free.period_returns[1])  # nothing changed hands
    rotating = run_basket(panel, sessions_, lambda j: everyone[j * 5 : j * 5 + 10], 0.001)
    assert rotating.turnovers.tolist() == [1.0, 0.5, 0.5]


def test_path_stats_on_a_known_curve():
    curve = np.array([1.1, 1.21, 0.9, 1.0])
    stats = path_stats(curve)
    assert stats["maxDrawdown"] == pytest.approx(0.9 / 1.21 - 1)
    assert stats["annualReturn"] == pytest.approx(1.0 ** (252 / 4) - 1)


def test_basket_study_reports_the_comparison(panel):
    ks = np.arange(260, 880, 21)
    raw = compute_features(panel, ks)
    eligible = eligibility(panel, ks, raw, universe="listed", exclude=[], min_price=1.0)
    pred = np.where(eligible, raw[:, :, FEATURE_INDEX["mom_12_1"]], np.nan)
    study = basket_study(panel, ks, eligible, pred, np.arange(0, ks.size, 3), size=8, max_per_sector=3, cost=0.001, market="SPY", equal_weight="RSP", bootstrap={"blockLength": 2, "reps": 200, "seed": 1}, step_sessions=63)
    assert study["periods"] == (ks.size - 1) // 3
    assert study["sectorsHeld"] >= 3
    assert study["excess"]["annualInterval"][0] < study["excess"]["annual"] < study["excess"]["annualInterval"][1]
    assert 0 <= study["excess"]["beatShare"] <= 1
    assert study["marketFund"]["annualReturn"] == pytest.approx(study["equalWeightFund"]["annualReturn"])


# ---------------------------------------------------------------------------
# Long-horizon risk and the fund windows
# ---------------------------------------------------------------------------


def test_risk_calibration_separates_calm_from_wild_stocks():
    wide = make_panel(n_stocks=60, n_sessions=1400, seed=31)
    ks = np.arange(260, 1400, 21)
    raw = compute_features(wide, ks)
    eligible = eligibility(wide, ks, raw, universe="listed", exclude=[], min_price=1.0)
    study = calibrate(wide, ks, eligible, raw, window_from=str(wide.dates[260]), horizon=252, deep_drawdown=-0.3, loss=-0.2, subperiods=[{"from": str(wide.dates[0]), "to": str(wide.dates[-1])}], min_stocks=20, step=21)
    q = study["quintiles"]
    assert [row["quintile"] for row in q] == [1, 2, 3, 4, 5]
    assert q[0]["medianVolatility"] < q[4]["medianVolatility"]
    assert q[0]["deepDrawdownShare"] < q[4]["deepDrawdownShare"]
    assert q[0]["medianRealizedVolatility"] < q[4]["medianRealizedVolatility"]
    assert study["persistence"]["mean"] > 0.6  # each synthetic stock keeps its own volatility
    assert study["persistence"]["dates"] == len(range(0, study["dates"], 12))
    assert study["subperiods"][0]["deepDrawdownShare"] == [row["deepDrawdownShare"] for row in q]


def test_forecast_volatility_and_drawdown_follow_their_definitions():
    rng = np.random.default_rng(3)
    log_returns = rng.normal(0, 0.01, 400)
    expected = np.sqrt(0.5 * np.var(log_returns[-20:], ddof=1) + 0.5 * np.var(log_returns[-252:], ddof=1)) * np.sqrt(252)
    assert forecast_volatility(log_returns) == pytest.approx(expected)
    assert forecast_volatility(log_returns[:100]) is None
    assert max_drawdown(np.array([1.0, 2.0, 1.0, 3.0, 2.4])) == pytest.approx(-0.5)


def test_profile_reads_the_model_features(panel):
    ks = np.array([panel.n_sessions - 1])
    raw = compute_features(panel, ks)
    row = profile(panel.bars[2], raw[0, 2], drawdown_sessions=500)
    assert row["volatility"] == pytest.approx(raw[0, 2, FEATURE_INDEX["vol_252"]])
    assert row["beta"] == pytest.approx(raw[0, 2, FEATURE_INDEX["beta_252"]])
    assert row["drawdownSessions"] == 500 and row["maxDrawdown"] <= 0


def test_window_outcomes_of_a_steady_climb_and_of_a_crash():
    steady = 100 * 1.1 ** (np.arange(252 * 6 + 1) / 252)
    row = window_outcomes(steady, 5, 21)
    assert row["windows"] == 13 and row["positiveShare"] == 1.0  # starts 0, 21, ..., 252
    assert row["annualReturn"]["worst"] == pytest.approx(0.1) and row["annualReturn"]["best"] == pytest.approx(0.1)
    assert row["drawdown"]["worst"] == 0.0
    assert window_outcomes(steady[:100], 1, 21) is None
    crash = np.concatenate((np.linspace(100, 200, 300), np.linspace(200, 100, 300)))
    assert window_outcomes(crash, 1, 21)["positiveShare"] < 0.6


def test_deepest_drawdown_dates_and_recovery():
    dates = sessions(8)
    prices = np.array([10.0, 12.0, 9.0, 6.0, 8.0, 12.0, 13.0, 11.0])
    bars = Bars("F", dates, prices, prices, prices, prices, prices, prices)
    fall = deepest_drawdown(bars)
    assert fall["depth"] == pytest.approx(-0.5)
    assert fall["peak"] == str(dates[1]) and fall["trough"] == str(dates[3]) and fall["recovered"] == str(dates[5])
    assert fall["sessionsToRecover"] == 4 and fall["longestUnderwaterSessions"] == 3
    unrecovered = Bars("F", dates[:5], *([prices[:5]] * 6))
    assert deepest_drawdown(unrecovered)["recovered"] is None


def test_fund_history_keeps_only_windows_the_history_holds(panel):
    history = fund_history(panel.market, [1, 3, 10], 21)
    assert [row["years"] for row in history["windows"]] == [1, 3]
    assert history["symbol"] == "SPY" and history["from"] == str(panel.dates[0])
