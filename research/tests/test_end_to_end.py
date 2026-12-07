"""The command line from cached bars to the published files, on a synthetic market."""

import json
import shutil

import numpy as np
import pytest

from mlrank import run
from mlrank.data import Bars
from mlrank.report import render_report, round_floats
from tests.conftest import SECTORS, make_bars, sessions

DAY_MS = 86_400_000
N_SESSIONS = 3000
N_STOCKS = 60


def write_cache(cache, bars: Bars, splits: list[dict] | None = None) -> None:
    rows = [
        {"t": int(d) * DAY_MS, "o": float(o), "h": float(h), "l": float(l), "c": float(c), "adjClose": float(a), "v": float(v)}
        for d, o, h, l, c, a, v in zip(bars.dates.astype(int), bars.open, bars.high, bars.low, bars.close, bars.adj_close, bars.volume)
    ]
    (cache / f"{bars.symbol}.json").write_text(json.dumps({"symbol": bars.symbol, "fetchedAt": "2012-01-01T00:00:00Z", "from": "2000-01-01", "bars": rows, "splits": splits or []}))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A cache of 60 stocks whose drift flips in long regimes (so momentum is real), three funds, and a config."""
    root = tmp_path_factory.mktemp("world")
    cache = root / "cache"
    cache.mkdir()
    rng = np.random.default_rng(42)
    dates = sessions(N_SESSIONS)
    market_r = rng.normal(0.0003, 0.01, N_SESSIONS)
    for symbol in ("SPY", "RSP", "QQQ"):
        close = 100 * np.exp(np.cumsum(market_r + rng.normal(0, 0.001, N_SESSIONS)))
        open_ = np.concatenate(([100.0], close[:-1]))
        write_cache(cache, Bars(symbol, dates, open_, np.maximum(open_, close), np.minimum(open_, close), close, close, np.full(N_SESSIONS, 1e8)))
    constituents = []
    for i in range(N_STOCKS):
        symbol = f"S{i:03d}"
        regime = np.sign(rng.normal(size=N_SESSIONS // 200 + 2))
        drift = 0.0012 * np.repeat(regime, 200)[rng.integers(0, 200) :][:N_SESSIONS]
        base = make_bars(symbol, dates, rng, drift=drift, vol=0.012 + 0.02 * rng.random(), price=20 + 80 * rng.random())
        factor = np.exp(np.cumsum((0.5 + rng.random()) * market_r))
        stock = Bars(symbol, dates, base.open * factor, base.high * factor, base.low * factor, base.close * factor, base.adj_close * factor, base.volume)
        splits = None
        if i == 0:
            # S000 as Yahoo would serve it after a 4-for-1 on session 1500 and a larger split after the last bar: every
            # price divided by the same number, so the series stays smooth and the served close never reaches 50
            # cents, the volume multiplied, both events listed. Scaling it draws nothing from the generator, so every
            # other stock is as it would be without this. A floor that read the served close would drop the stock on
            # every date.
            late = float(np.ceil(2 * stock.close.max()))
            stock = Bars(symbol, dates, stock.open / late, stock.high / late, stock.low / late, stock.close / late, stock.adj_close / late, stock.volume * late)
            splits = [
                {"t": int(dates[1500].astype(int)) * DAY_MS, "numerator": 4, "denominator": 1, "ratio": "4:1"},
                {"t": (int(dates[-1].astype(int)) + 1) * DAY_MS, "numerator": late, "denominator": 1, "ratio": f"{late:g}:1"},
            ]
        write_cache(cache, stock, splits)
        constituents.append({"symbol": symbol, "name": f"Company {i}", "sector": SECTORS[i % 4], "gicsSector": "x", "subIndustry": "x", "dateAdded": "1990-01-01"})
    (root / "universe.json").write_text(json.dumps({"source": "synthetic", "license": "none", "retrievedAt": "2012-01-01T00:00:00Z", "count": N_STOCKS, "constituents": constituents}))
    day = lambda k: str(dates[k])  # noqa: E731
    config = {
        "changes": [],
        "data": {"universe": "universe.json", "from": day(0), "to": day(N_SESSIONS - 1), "market": "SPY", "equalWeight": "RSP", "funds": ["SPY", "QQQ", "RSP"], "shareClassPairs": [], "exclude": [], "minPrice": 1},
        "grid": {"start": day(300), "step": 21},
        "horizons": [21, 63],
        "universe": {"primary": "members", "robustness": "listed", "minStocksPerDate": 20, "pointInTime": False},
        "walkForward": {"oosFrom": day(1400), "refitEvery": 12, "minTrainDates": 30, "innerValidationDates": 12},
        "windows": {
            "main": {"from": day(1400), "to": day(2400)},
            "holdout": {"from": day(2401), "to": day(N_SESSIONS - 1)},
            "subperiods": [{"from": day(1400), "to": day(1900)}, {"from": day(1901), "to": day(2400)}],
        },
        "models": {
            "ridge": {"alphas": [1, 100]},
            "lgbm": {"params": {"learning_rate": 0.1, "num_leaves": 4, "min_data_in_leaf": 40}, "rounds": [20, 40], "seeds": [1, 2], "threads": 1},
        },
        "test": {"primary": {"model": "lgbm", "days": 63}, "baseline": "composite", "alpha": 0.05, "power": 0.8, "costBpsPerSide": 10, "exWinnersShare": 0.1},
        "basket": {"model": "lgbm", "days": 63, "size": 10, "maxPerSector": 4, "bootstrap": {"blockLength": 2, "reps": 200, "seed": 1}},
        "checks": {"model": "lgbm", "days": 63, "seed": 5, "leakNoise": 1},
        "risk": {"from": day(300), "horizon": 252, "deepDrawdown": -0.3, "loss": -0.2, "drawdownSessions": 500, "subperiods": [{"from": day(0), "to": day(1500)}, {"from": day(1501), "to": day(N_SESSIONS - 1)}]},
        "core": {"years": [1, 3, 5], "step": 21},
    }
    (root / "config.json").write_text(json.dumps(config))
    args = ["--config", str(root / "config.json"), "--cache", str(cache), "--out", str(root / "out"), "--publish", str(root / "repo")]
    return root, args


def test_check_passes_without_the_apps_study(world, capsys):
    _, args = world
    assert run.main(["check", *args]) == 0
    assert "Parity with lib/factor-research.json: not run" in capsys.readouterr().out


def test_a_cache_without_a_single_split_event_stops_the_run(world, tmp_path):
    # Sixty stocks over twelve years with no split at all: the events were lost on the way, and the price floor
    # would read the split-adjusted close again without anything else failing.
    root, _ = world
    cache = tmp_path / "cache"
    shutil.copytree(root / "cache", cache)
    file = json.loads((cache / "S000.json").read_text())
    (cache / "S000.json").write_text(json.dumps({**file, "splits": []}))
    with pytest.raises(SystemExit, match=f"No split event in {N_STOCKS} stocks"):
        run.main(["check", "--config", str(root / "config.json"), "--cache", str(cache), "--out", str(tmp_path / "out"), "--publish", str(tmp_path / "repo")])


def test_blind_run_leaves_the_holdout_and_the_published_files_alone(world):
    root, args = world
    assert run.main(["research", *args]) == 0
    evidence = json.loads((root / "out" / "ml-research-main.json").read_text())
    assert evidence["holdoutUnblinded"] is False
    assert evidence["primary"]["conditions"]["holdoutPositive"] is None
    assert evidence["primary"]["verdict"] in ("inconclusive", "inverse")  # never a pass while the holdout is blind
    assert evidence["basket"]["holdout"] is None and evidence["live"] is None
    assert all("holdout" not in row for row in evidence["results"])
    assert not (root / "repo").exists()


def test_unblinded_run_publishes_consistent_files(world):
    root, args = world
    cached = sorted(path.name for path in (root / "out").glob("pred-*.npz"))
    assert run.main(["research", "--unblind", *args]) == 0
    assert sorted(path.name for path in (root / "out").glob("pred-*.npz")) == cached  # walk-forwards were reused
    evidence = json.loads((root / "repo" / "lib" / "ml-research.json").read_text())
    long_term = json.loads((root / "repo" / "lib" / "long-term.json").read_text())
    report = (root / "repo" / "docs" / "ml-model.md").read_text(encoding="utf-8")

    assert [(row["model"], row["days"]) for row in evidence["results"]] == [(m, h) for h in (21, 63) for m in ("composite", "ridge", "lgbm")]
    primary = next(row for row in evidence["results"] if row["model"] == "lgbm" and row["days"] == 63)
    assert primary["holmP"] == primary["p"]
    assert primary["ic"] > 0.03  # momentum was planted
    assert evidence["primary"]["verdict"] in ("pass", "inconclusive", "inverse")
    assert evidence["primary"]["conditions"]["holdoutPositive"] in (True, False)
    assert all(row["holdout"]["dates"] > 0 for row in evidence["results"])
    assert abs(evidence["checks"]["shuffledLabels"]["t"]) < 4  # 16 dates: |t| beyond 4 is a leak, not luck
    assert evidence["checks"]["plantedLeak"]["ic"] > 0.3
    assert evidence["checks"]["parity"] == {"rows": 0, "ok": None, "largestDifference": None}
    assert evidence["basket"]["main"]["lgbm"]["periods"] > 5 and evidence["basket"]["holdout"]["lgbm"]["periods"] > 1
    assert len(evidence["importance"]) == len(evidence["model"]["features"])
    assert sum(item["share"] for item in evidence["importance"]) == pytest.approx(1.0, abs=1e-3)
    assert [row["days"] for row in evidence["live"]["models"]] == [21, 63]
    assert len(evidence["hindsight"]) == 4  # main, two subperiods, holdout

    assert long_term["asOf"] == evidence["data"]["to"] and long_term["dataHash"] == evidence["data"]["hash"]
    assert [fund["symbol"] for fund in long_term["funds"]] == ["SPY", "QQQ", "RSP"]
    assert len(long_term["candidates"]) == N_STOCKS
    # The split events of the cache reached the panel: S000, served under 50 cents on every day, traded far above a
    # dollar and is in. (Its second event lies after the last bar, so the panel shows one step.)
    integrity = evidence["data"]["integrity"]
    assert (integrity["splitEvents"], integrity["symbolsWithSplits"], integrity["unadjustedSplits"]) == (1, 1, 0)
    assert "S000" in {row["symbol"] for row in long_term["candidates"]}
    assert evidence["design"]["stocksPerDate"]["members"]["max"] == N_STOCKS
    volatilities = [row["volatility"] for row in long_term["candidates"]]
    assert volatilities == sorted(volatilities)
    assert sorted({row["quintile"] for row in long_term["candidates"]}) == [1, 2, 3, 4, 5]
    # The synthetic universe is not point-in-time either, so even a pass is recorded and not adopted.
    assert evidence["primary"]["adopted"] is False
    assert evidence["primary"]["blockedBy"] == ("survivor_universe" if evidence["primary"]["verdict"] == "pass" else None)
    assert long_term["ranking"]["shown"] is False
    assert all("percentile" not in row for row in long_term["candidates"])
    assert [row["tercile"] for row in evidence["diagnostics"]["sizeTerciles"]] == [1, 2, 3]
    assert {row["feature"] for row in evidence["diagnostics"]["tilt"]} == {row["feature"] for row in evidence["diagnostics"]["featureIc"]}
    assert "## Survivorship: what an IC on this universe is worth" in report
    assert [row["quintile"] for row in long_term["risk"]["quintiles"]] == [1, 2, 3, 4, 5]

    assert report == render_report(evidence, long_term)  # the document is a pure function of the two files
    for heading in ("## 中文摘要", "## Verdict", "## Results, main window", "## Holdout", "## Power", "## A diversified basket", "## Checks on the harness", "## Limitations"):
        assert heading in report
    assert "None" not in report and "nan" not in report.lower().replace("finance", "")

    # Nothing was changed after the settings were pinned, so the holdout is a first look and the document says so.
    assert "evaluated once after everything else was final." in report and "只看了一次" in report
    assert "## Design\n\nPinned in research/config.json before any model result was computed.\n" in report
    # A change made before the holdout was opened is listed; one made after it also takes "evaluated once" away.
    before = {"date": "2012-01-01", "stage": "Before the holdout window was evaluated.", "holdoutSeen": False, "change": "Added X.", "reason": "Because Y."}
    after = {"date": "2012-01-02", "stage": "After the holdout window had been evaluated.", "holdoutSeen": True, "change": "Corrected Z.", "reason": "Because W."}
    with_changes = lambda changes: render_report({**evidence, "config": {**evidence["config"], "changes": changes}}, long_term)  # noqa: E731
    early = with_changes([before])
    assert "- **2012-01-01. Before the holdout window was evaluated.** Added X. Reason: Because Y." in early
    assert "except for what the 1 entry above changed." in early
    assert "evaluated once after everything else was final." in early and "只看了一次" in early
    late = with_changes([before, after])
    assert "- **2012-01-02. After the holdout window had been evaluated.** Corrected Z. Reason: Because W." in late
    assert "except for what the 2 entries above changed." in late
    assert "evaluated once" not in late and "只看了一次" not in late
    assert "computed again after a change made once it had been seen (in the list under the verdict): these are not first-look numbers." in late
    assert "computed again after what was changed once it had been seen (in the list under the verdict), so not a first look." in late
    assert "computed again after 2 changes made once it had been seen" in with_changes([before, after, {**after, "date": "2012-01-03"}])
    assert "已不是第一次看：首次评估之后，因 Verdict 一节列出的 1 处改动重新计算过" in late
    assert "It has now been seen, and computed again after a change made since (listed under the verdict)." in late
    # The note stands at both places that print a model's holdout result outside the Holdout section: the survivorship
    # bullet and the holdout basket.
    second_look = "These holdout figures were computed again after what was changed once the window had been seen (in the list under the verdict), so they are not a first look."
    assert late.count(second_look) == 2 and second_look not in early and second_look not in report
    assert f"dates at 21 sessions. {second_look}" in late and f"Holdout window: {evidence['basket']['holdout']['lgbm']['periods']} holding periods" in late
    # A blind render of the same evidence claims nothing about the past that the change list contradicts.
    blind = render_report({**evidence, "holdoutUnblinded": False, "config": {**evidence["config"], "changes": [before, after]}}, long_term)
    assert "Still blind" not in blind and "Not evaluated in this run; it had been evaluated before (see the changes listed under the verdict)." in blind
    assert "- **Holdout.** Not evaluated in this run.\n" in render_report({**evidence, "holdoutUnblinded": False}, long_term)
    # Every stock of the synthetic market is a random walk off the cent grid, and the document says what that means.
    assert f"the closes of {N_STOCKS} stocks (S000, S001, S002, S003, S004, S005 and {N_STOCKS - 6} more) are off the cent grid" in report


def test_a_change_to_the_settings_must_say_whether_the_holdout_had_been_seen(tmp_path):
    entry = {"date": "2012-01-02", "stage": "After the holdout window had been evaluated.", "holdoutSeen": True, "change": "Corrected Z.", "reason": "Because W."}
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"changes": [entry]}))
    assert run.load_config(path)["changes"] == [entry]
    for broken in ({key: value for key, value in entry.items() if key != "holdoutSeen"}, {**entry, "holdoutSeen": "yes"}, {**entry, "note": "x"}, "a sentence"):
        path.write_text(json.dumps({"changes": [broken]}))
        with pytest.raises(SystemExit, match="must hold date, stage, holdoutSeen, change, reason"):
            run.load_config(path)


def test_round_floats_makes_plain_json():
    value = round_floats({"a": np.float64(0.123456789), "b": np.int64(3), "c": [np.nan, np.inf, 2.0], "d": np.bool_(True), "e": (1.5, "x"), 7: None})
    assert value == {"a": 0.12346, "b": 3, "c": [None, None, 2], "d": True, "e": [1.5, "x"], "7": None}
    assert json.loads(json.dumps(value)) == value
