"""Command line of the research.

    python -m mlrank.run check                 integrity of the cached bars, and parity with the app's factor study
    python -m mlrank.run research              the pre-registered study on the main window; the holdout stays blind
    python -m mlrank.run research --unblind    the same plus the holdout window, the live ranking and the long-term
                                               statistics; writes lib/ml-research.json, lib/long-term.json and
                                               docs/ml-model.md

Run from research/ with its virtual environment. Walk-forward predictions are cached under research/out/, keyed by the
data hash and the config hash, so the second command only adds what the first left out. The holdout window is meant to
be looked at once, after everything else is final: re-running --unblind after changing the model turns it into a
window the model was tuned on. A change made after it was seen goes into the config's `changes` with holdoutSeen
true, and the report then stops calling its numbers a first look.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from . import MODEL_NAME, MODEL_VERSION
from . import parity as parity_module
from .core import fund_history
from .data import DEFAULT_CACHE_DIR, Panel, build_panel, check_integrity, data_hash, load_bars, load_universe
from .diagnostics import feature_ics, prediction_tilt, size_terciles
from .evaluate import Context, ex_post_winners, gate, hindsight, in_window, paired_difference, power_row, sampling_noise, signal_dates, summarize
from .features import FEATURE_INDEX, FEATURE_NAMES, FEATURES, composite_score, compute_features, eligibility, rank_transform
from .labels import excess_returns, forward_returns, market_forward_returns, rank_labels
from .models import build_specs
from .portfolio import basket_study
from .report import render_report, round_floats
from .risk import calibrate, profile
from .stats import average_ranks, benjamini_hochberg, holm
from .walkforward import fit_live, walk_forward

RESEARCH_DIR = Path(__file__).resolve().parent.parent
REPO = RESEARCH_DIR.parent
MODELS = ("composite", "ridge", "lgbm")
#: From this many stocks on, a panel without a single split event is taken for lost events (as scripts/ml-bars.ts).
MIN_STOCKS_FOR_SPLITS = 50


#: What an entry of the config's `changes` holds. holdoutSeen: the holdout window had been evaluated by then, which
#: the report needs to know before it calls the holdout numbers a first look.
CHANGE_KEYS = ("date", "stage", "holdoutSeen", "change", "reason")


def load_config(path: Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as handle:
        config = json.load(handle)
    for change in config["changes"]:
        if not isinstance(change, dict) or sorted(change) != sorted(CHANGE_KEYS) or not isinstance(change["holdoutSeen"], bool):
            raise SystemExit(f"An entry of changes in {path} must hold {', '.join(CHANGE_KEYS)}, with holdoutSeen true or false: {json.dumps(change)[:160]}")
    return config


def config_hash(config: dict[str, Any]) -> str:
    """Eight hex digits over every setting (not the comment): results from different settings never share a cache."""
    body = {key: value for key, value in config.items() if key != "$comment"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:8]


def say(message: str) -> None:
    print(message, flush=True)


@dataclass
class Universe:
    name: str
    eligible: np.ndarray
    x: np.ndarray
    composite: np.ndarray


@dataclass
class Study:
    config: dict[str, Any]
    panel: Panel
    provenance: dict[str, Any]
    integrity: dict[str, Any]
    data_hash: str
    config_hash: str
    grid_k: np.ndarray
    raw: np.ndarray
    universes: dict[str, Universe]
    first: int
    out_dir: Path
    cache_dir: Path
    base_dir: Path

    @property
    def dates(self) -> np.ndarray:
        return self.panel.dates[self.grid_k]


def open_study(config: dict[str, Any], cache_dir: Path, out_dir: Path, base_dir: Path) -> Study:
    """Loads the panel, stops on an integrity problem, and prepares features and both cross-sections. `base_dir` is
    the folder of the config file, which the universe path is relative to."""
    data = config["data"]
    constituents, provenance = load_universe(base_dir / data["universe"])
    extra = [symbol for symbol in data["funds"] if symbol != data["market"]]
    started = time.time()
    panel = build_panel(constituents, cache_dir, market=data["market"], extra=extra, data_from=data["from"], data_to=data["to"])
    report = check_integrity(panel, share_class_pairs=data["shareClassPairs"])
    for warning in report.warnings:
        say(f"  note: {warning}")
    if not report.ok:
        raise SystemExit("Integrity problems:\n  " + "\n  ".join(report.problems))
    # Dozens of stocks over years always hold splits. None in the panel means the events were lost on the way from
    # the cache, and the price floor would read the split-adjusted close again without anything else failing.
    if panel.n_stocks >= MIN_STOCKS_FOR_SPLITS and report.stats["splitEvents"] == 0:
        raise SystemExit(f"No split event in {panel.n_stocks} stocks: the price floor cannot tell a traded price from an adjusted one. Download the bars again with `npm run ml:bars`.")
    if str(panel.dates[-1]) != data["to"]:
        raise SystemExit(f"The cache ends on {panel.dates[-1]}, the config pins {data['to']}.")
    grid_k = np.arange(panel.index_of(config["grid"]["start"]), panel.n_sessions, config["grid"]["step"])
    raw = compute_features(panel, grid_k)
    universes = {}
    for name in (config["universe"]["primary"], config["universe"]["robustness"]):
        eligible = eligibility(panel, grid_k, raw, universe=name, exclude=data["exclude"], min_price=data["minPrice"])
        universes[name] = Universe(name, eligible, rank_transform(raw, eligible), composite_score(raw, eligible))
    first = int(np.searchsorted(panel.dates[grid_k], np.datetime64(config["walkForward"]["oosFrom"], "D")))
    study = Study(config, panel, provenance, report.stats, data_hash(panel), config_hash(config), grid_k, raw, universes, first, out_dir, cache_dir, base_dir)
    say(f"  {panel.n_stocks} stocks x {panel.n_sessions} sessions to {panel.dates[-1]}, {grid_k.size} grid dates, data {study.data_hash}, config {study.config_hash} ({time.time() - started:.0f} s)")
    return study


@dataclass
class Horizon:
    h: int
    ctx: Context
    y: np.ndarray


def horizon(study: Study, universe: Universe, h: int, winners: np.ndarray) -> Horizon:
    """Labels and the evaluation context of one horizon on one cross-section."""
    config = study.config
    minimum = config["universe"]["minStocksPerDate"]
    returns = forward_returns(study.panel, study.grid_k, h)
    excess = excess_returns(returns, universe.eligible, minimum)
    beta = study.raw[:, :, FEATURE_INDEX["beta_252"]]
    market = market_forward_returns(study.panel, study.grid_k, h)
    excess_beta = excess_returns(returns - beta * market[:, None], universe.eligible, minimum)
    ctx = Context(study.dates, study.grid_k, universe.eligible, excess, excess_beta, study.panel.sectors, h, config["grid"]["step"], minimum, config["test"]["costBpsPerSide"] / 1e4, winners)
    return Horizon(h, ctx, rank_labels(excess))


def cached_walk_forward(study: Study, tag: str, spec: Any, x: np.ndarray, y: np.ndarray, eligible: np.ndarray, h: int) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Walk-forward predictions, from research/out/ when this data, config and variant were run before."""
    path = study.out_dir / f"pred-{study.data_hash}-{study.config_hash}-{tag}-{spec.name}-{h}.npz"
    if path.exists():
        saved = np.load(path, allow_pickle=False)
        return saved["predictions"], json.loads(str(saved["refits"]))
    wf = study.config["walkForward"]
    started = time.time()
    result = walk_forward(spec, x, y, eligible, study.grid_k, h, first=study.first, refit_every=wf["refitEvery"], min_train_dates=wf["minTrainDates"], inner_validation_dates=wf["innerValidationDates"])
    refits = [{"date": str(study.dates[r.grid_index]), "trainDates": r.train_dates, "trainRows": r.train_rows, "chosen": r.chosen, "validation": r.validation} for r in result.refits]
    study.out_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, predictions=result.predictions, refits=json.dumps(refits))
    say(f"    {tag} {spec.name} h={h}: {len(refits)} refits in {time.time() - started:.0f} s")
    return result.predictions, refits


def slim(row: dict[str, Any]) -> dict[str, Any]:
    """The part of a summary that a short window can support."""
    return {key: row[key] for key in ("dates", "ic", "sd", "t", "p", "allDates", "spread", "spreadT", "topExcess", "turnover", "netTopExcessAnnual", "stocksPerDate")}


def chosen_counts(refits: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for refit in refits:
        counts[str(refit["chosen"])] = counts.get(str(refit["chosen"]), 0) + 1
    return counts


def study_universe(study: Study, universe: Universe, horizons: list[int], unblind: bool) -> dict[str, Any]:
    """Every model at the given horizons on one cross-section: predictions, summaries, refit choices."""
    config = study.config
    windows = config["windows"]
    specs = build_specs(config["models"])
    k_from = study.panel.index_of(windows["main"]["from"])
    k_to = study.panel.last_index_on_or_before(windows["main"]["to"])
    ever = universe.eligible[in_window(study.dates, windows["main"])].any(axis=0)
    winners = ex_post_winners(study.panel, k_from, k_to, config["test"]["exWinnersShare"], ever)
    out: dict[str, Any] = {"horizons": {}, "predictions": {}, "rows": [], "refits": {}}
    for h in horizons:
        hz = horizon(study, universe, h, winners)
        out["horizons"][h] = hz
        for model in MODELS:
            if model == "composite":
                pred = universe.composite
            else:
                pred, refits = cached_walk_forward(study, universe.name, specs[model], universe.x, hz.y, universe.eligible, h)
                out["refits"][(model, h)] = refits
            out["predictions"][(model, h)] = pred
            row = {"model": model, "days": h, **summarize(pred, hz.ctx, windows["main"], windows["subperiods"])}
            if model != "composite":
                row["chosen"] = chosen_counts(out["refits"][(model, h)])
            if unblind:
                row["holdout"] = slim(summarize(pred, hz.ctx, windows["holdout"], []))
            out["rows"].append(row)
    return out


def run_checks(study: Study, universe: Universe, hz: Horizon) -> dict[str, Any]:
    """Two controls on the harness itself, on the main window.

    Shuffled labels: the model is trained on labels permuted within each date. Its out-of-sample predictions must not
    rank those labels; an IC could only come from a label leaking into the fit that predicts it.
    Planted leak: a noisy copy of the label is added as a feature. The out-of-sample IC must jump, or the harness
    could not see a signal if there were one.
    """
    config = study.config
    settings = config["checks"]
    spec = build_specs(config["models"])[settings["model"]]
    rng = np.random.default_rng(settings["seed"])
    shuffled = hz.y.copy()
    for d in range(shuffled.shape[0]):
        have = np.flatnonzero(np.isfinite(shuffled[d]))
        shuffled[d, have] = rng.permutation(shuffled[d, have])
    pred, _ = cached_walk_forward(study, f"{universe.name}-shuffled", spec, universe.x, shuffled, universe.eligible, hz.h)
    against_shuffled = Context(**{**hz.ctx.__dict__, "excess": shuffled, "excess_beta": shuffled})
    placebo = summarize(pred, against_shuffled, config["windows"]["main"], [])
    true_labels = summarize(pred, hz.ctx, config["windows"]["main"], [])

    noisy = hz.y + rng.normal(0, settings["leakNoise"] * np.sqrt(1 / 12), hz.y.shape)
    leak = np.zeros(hz.y.shape)
    for d in range(noisy.shape[0]):
        have = np.flatnonzero(np.isfinite(noisy[d]))
        if have.size:
            leak[d, have] = (average_ranks(noisy[d, have]) - 0.5) / have.size - 0.5
    leaked, _ = cached_walk_forward(study, f"{universe.name}-leak", spec, np.concatenate([universe.x, leak[:, :, None]], axis=2), hz.y, universe.eligible, hz.h)
    planted = summarize(leaked, hz.ctx, config["windows"]["main"], [])
    pick = lambda row: {key: row[key] for key in ("dates", "ic", "t", "p")}  # noqa: E731
    return {"model": settings["model"], "days": hz.h, "shuffledLabels": {**pick(placebo), "icAgainstTrueLabels": true_labels["ic"]}, "plantedLeak": {**pick(planted), "labelCorrelation": float(1 / np.sqrt(1 + settings["leakNoise"] ** 2))}}


def baskets(study: Study, universe: Universe, hz: Horizon, predictions: dict[str, np.ndarray], unblind: bool) -> dict[str, Any]:
    config = study.config
    settings = config["basket"]
    out: dict[str, Any] = {}
    for name, window in (("main", config["windows"]["main"]), ("holdout", config["windows"]["holdout"])):
        if name == "holdout" and not unblind:
            out[name] = None
            continue
        rebalances = signal_dates(hz.ctx, window, 0)
        rebalances = rebalances[(rebalances >= study.first) & (study.grid_k[rebalances] + 1 < study.panel.n_sessions)]
        out[name] = {
            model: basket_study(
                study.panel,
                study.grid_k,
                universe.eligible,
                pred,
                rebalances,
                size=settings["size"],
                max_per_sector=settings["maxPerSector"],
                cost=config["test"]["costBpsPerSide"] / 1e4,
                market=config["data"]["market"],
                equal_weight=config["data"]["equalWeight"],
                bootstrap=settings["bootstrap"],
                step_sessions=hz.h,
            )
            for model, pred in predictions.items()
        }
    return out


def live_ranking(study: Study, universe: Universe, horizons: dict[int, Horizon]) -> dict[str, Any]:
    """Today's scores: for each horizon a model trained on every closed label, applied to the last session."""
    config = study.config
    spec = build_specs(config["models"])["lgbm"]
    k_now = study.panel.n_sessions - 1
    raw_now = compute_features(study.panel, np.array([k_now]))
    eligible_now = eligibility(study.panel, np.array([k_now]), raw_now, universe="listed", exclude=config["data"]["exclude"], min_price=config["data"]["minPrice"])
    x_now = rank_transform(raw_now, eligible_now)
    members = np.flatnonzero(eligible_now[0])
    out: dict[str, Any] = {"asOf": str(study.panel.dates[k_now]), "members": members, "raw": raw_now[0], "percentiles": {}, "models": {}, "importance": []}
    for h, hz in horizons.items():
        live = fit_live(spec, universe.x, hz.y, universe.eligible, study.grid_k, h, k_now=k_now, inner_validation_dates=config["walkForward"]["innerValidationDates"])
        score = spec.predict_final(live.model, x_now[0][members])
        out["percentiles"][h] = (average_ranks(score) - 0.5) / members.size * 100
        out["models"][h] = {"days": h, "chosen": live.chosen, "trainDates": live.train_dates, "trainRows": live.train_rows, "lastLabel": str(study.panel.dates[live.last_label_session])}
        if h == config["test"]["primary"]["days"]:
            out["importance"] = sorted(spec.importance(live.model, FEATURE_NAMES), key=lambda item: -item["share"])
    return out


def parity_check(study: Study, repo: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The app's published factor ICs recomputed with this package (see parity.py). Without the app's files, or when
    none of its stocks are in this universe, the check is reported as not run."""
    config = study.config
    not_run: dict[str, Any] = {"rows": 0, "ok": None, "largestDifference": None}
    if not (repo / "lib" / "factor-research.json").exists():
        return [], not_run
    constituents = load_universe(study.base_dir / config["data"]["universe"])[0]
    table, ok = parity_module.compare(constituents, study.cache_dir, repo, market=config["data"]["market"], extra=[config["data"]["equalWeight"]], data_from=config["data"]["from"])
    if not table:
        return [], not_run
    return table, {"rows": len(table), "ok": ok, "largestDifference": max(abs(r["reproduced"]["ic"] - r["published"]["ic"]) for r in table)}


def run_research(study: Study, unblind: bool, repo: Path = REPO) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The whole study. Returns the evidence (lib/ml-research.json) and, when unblinded, the long-term page's data
    (lib/long-term.json)."""
    config = study.config
    windows = config["windows"]
    test = config["test"]
    primary_key = (test["primary"]["model"], test["primary"]["days"])
    members = study.universes[config["universe"]["primary"]]
    listed = study.universes[config["universe"]["robustness"]]

    say("Walk-forward on the primary universe")
    main = study_universe(study, members, config["horizons"], unblind)
    rows = main["rows"]
    secondary = [row for row in rows if (row["model"], row["days"]) != primary_key]
    p_values = [row["p"] if row["p"] is not None else 1.0 for row in secondary]
    for row, adjusted, q in zip(secondary, holm(p_values), benjamini_hochberg(p_values)):
        row["holmP"] = adjusted
        row["bhQ"] = q
    primary_row = next(row for row in rows if (row["model"], row["days"]) == primary_key)
    primary_row["holmP"] = primary_row["p"]
    primary_row["bhQ"] = primary_row["p"]

    hz = main["horizons"][primary_key[1]]
    pred = main["predictions"]
    comparisons = []
    for a, b in (("lgbm", "composite"), ("lgbm", "ridge"), ("ridge", "composite")):
        for h in config["horizons"]:
            comparisons.append({"a": a, "b": b, "days": h, **paired_difference(pred[(a, h)], pred[(b, h)], main["horizons"][h].ctx, windows["main"])})
    versus = next(c for c in comparisons if c["a"] == primary_key[0] and c["b"] == test["baseline"] and c["days"] == primary_key[1])
    verdict = gate(primary_row, versus, primary_row.get("holdout") if unblind else None, test["alpha"], bool(config["universe"]["pointInTime"]))
    say(f"  primary {primary_key[0]} h={primary_key[1]}: IC {primary_row['ic']:+.4f}, t {primary_row['t']:+.2f}, p {primary_row['p']:.3f}, signs {primary_row['signs']} -> {verdict['verdict']}")

    power = []
    for h in config["horizons"]:
        at_h = [row for row in rows if row["days"] == h]
        entry = power_row(h, at_h, test["alpha"], test["power"])
        entry["samplingNoise"] = sampling_noise(at_h[0]["stocksPerDate"])
        power.append(entry)

    say("Robustness universe, checks and baskets")
    robust = study_universe(study, listed, [primary_key[1]], unblind)
    for row in robust["rows"]:  # a robustness repeat: outside the family of tests, so nothing to adjust
        row["holmP"] = None
        row["bhQ"] = None
    checks = run_checks(study, members, hz)
    basket = baskets(study, members, hz, {"lgbm": pred[("lgbm", primary_key[1])], "composite": pred[("composite", primary_key[1])]}, unblind)
    hindsight_windows = [windows["main"], *windows["subperiods"], *([windows["holdout"]] if unblind else [])]
    gaps = hindsight(study.panel, study.grid_k, {"members": members.eligible, "listed": listed.eligible}, hindsight_windows, config["data"]["market"], config["data"]["equalWeight"])

    _, parity = parity_check(study, repo)
    primary_pred = pred[primary_key]
    listed_primary = next(row for row in robust["rows"] if row["model"] == primary_key[0])
    diagnostics = {
        "model": primary_key[0],
        "days": primary_key[1],
        "window": windows["main"],
        "tilt": prediction_tilt(primary_pred, study.raw, hz.ctx, windows["main"]),
        "featureIc": feature_ics(study.raw, hz.ctx, windows["main"]),
        "sizeTerciles": size_terciles(primary_pred, study.raw, hz.ctx, windows["main"]),
        "universes": {
            "members": {"ic": primary_row["ic"], "t": primary_row["t"], "stocksPerDate": primary_row["stocksPerDate"]},
            "listed": {"ic": listed_primary["ic"], "t": listed_primary["t"], "stocksPerDate": listed_primary["stocksPerDate"]},
        },
    }
    counts = lambda eligible: {"min": int(eligible[study.first :].sum(axis=1).min()), "median": int(np.median(eligible[study.first :].sum(axis=1))), "max": int(eligible[study.first :].sum(axis=1).max())}  # noqa: E731

    evidence: dict[str, Any] = {
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION, "features": [{"name": f.name, "description": f.description} for f in FEATURES], "settings": config["models"]},
        "config": {"hash": study.config_hash, "changes": config["changes"]},
        "data": {
            "hash": study.data_hash,
            "source": "Yahoo daily charts (npm run ml:bars)",
            "from": str(study.panel.dates[0]),
            "to": str(study.panel.dates[-1]),
            "stocks": study.panel.n_stocks,
            "sessions": study.panel.n_sessions,
            "universe": {**study.provenance, "excluded": config["data"]["exclude"]},
            "integrity": study.integrity,
        },
        "design": {
            "grid": config["grid"],
            "gridDates": int(study.grid_k.size),
            "horizons": config["horizons"],
            "universe": config["universe"],
            "minPrice": config["data"]["minPrice"],
            "stocksPerDate": {"members": counts(members.eligible), "listed": counts(listed.eligible)},
            "walkForward": config["walkForward"],
            "windows": windows,
            "test": test,
        },
        "holdoutUnblinded": unblind,
        "results": rows,
        "comparisons": comparisons,
        "primary": {"model": primary_key[0], "days": primary_key[1], "versusBaseline": versus, **verdict},
        "power": power,
        "hindsight": gaps,
        "listed": robust["rows"],
        "checks": {**checks, "parity": parity},
        "diagnostics": diagnostics,
        "basket": basket,
        "importance": [],
        "live": None,
    }

    if not unblind:
        return evidence, None

    say("Live models, long-horizon risk and fund histories")
    live = live_ranking(study, members, main["horizons"])
    evidence["importance"] = live["importance"]
    evidence["live"] = {"asOf": live["asOf"], "models": list(live["models"].values())}

    risk_settings = config["risk"]
    calibration = calibrate(
        study.panel,
        study.grid_k,
        members.eligible,
        study.raw,
        window_from=risk_settings["from"],
        horizon=risk_settings["horizon"],
        deep_drawdown=risk_settings["deepDrawdown"],
        loss=risk_settings["loss"],
        subperiods=risk_settings["subperiods"],
        min_stocks=config["universe"]["minStocksPerDate"],
        step=config["grid"]["step"],
    )
    shown = bool(verdict["adopted"])
    volatility = live["raw"][live["members"], FEATURE_INDEX["vol_252"]]
    order = np.argsort(volatility, kind="stable")
    quintile = np.empty(volatility.size, dtype=int)
    quintile[order] = (np.arange(volatility.size) * 5) // volatility.size + 1
    candidates = []
    for position, i in enumerate(live["members"]):
        figures = profile(study.panel.bars[i], live["raw"][i], drawdown_sessions=risk_settings["drawdownSessions"])
        row = {
            "symbol": study.panel.symbols[i],
            "name": study.panel.names[i],
            "sector": str(study.panel.sectors[i]),
            "quintile": int(quintile[position]),
            "volatility": figures["volatility"],
            "beta": figures["beta"],
            "forecastVolatility": figures["forecastVolatility"],
            "maxDrawdown": figures["maxDrawdown"],
        }
        if shown:
            row["percentile"] = float(live["percentiles"][primary_key[1]][position])
        candidates.append(row)
    candidates.sort(key=lambda row: (row["volatility"], row["symbol"]))
    cache = study.cache_dir
    to = np.datetime64(config["data"]["to"], "D")
    long_term = {
        "asOf": live["asOf"],
        "dataHash": study.data_hash,
        "funds": [fund_history(load_bars(cache, symbol, to), config["core"]["years"], config["core"]["step"]) for symbol in config["data"]["funds"]],
        "risk": calibration,
        "quintileBounds": [float(q) for q in np.quantile(volatility, [0.2, 0.4, 0.6, 0.8])],
        "drawdownSessions": risk_settings["drawdownSessions"],
        "ranking": {"shown": shown, "verdict": verdict["verdict"], "blockedBy": verdict["blockedBy"], "model": primary_key[0], "days": primary_key[1]},
        "candidates": candidates,
    }
    return evidence, long_term


def dump_long_term(long_term: dict[str, Any]) -> str:
    """lib/long-term.json: indented like the other committed research files, with one line per constituent so the
    file stays small and a refresh shows as one changed line per stock."""
    head = json.dumps({key: value for key, value in long_term.items() if key != "candidates"}, indent=2, ensure_ascii=False)
    rows = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in long_term["candidates"])
    return head[: head.rindex("}")].rstrip() + ',\n  "candidates": [\n' + rows + "\n  ]\n}\n"


def print_table(evidence: dict[str, Any]) -> None:
    say("\n model      h  dates      IC       t       p   holm   signs      spread   turnover")
    for row in evidence["results"]:
        signs = "".join("+" if s > 0 else "-" if s < 0 else "0" for s in row["signs"])
        say(f" {row['model']:9s} {row['days']:3d} {row['dates']:5d}  {row['ic']:+.4f}  {row['t']:+6.2f}  {row['p']:.3f}  {row['holmP']:.2f}   {signs:5s}  {row['spread']:+.4f}   {row['turnover']:.2f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mlrank.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "research"))
    parser.add_argument("--config", default=str(RESEARCH_DIR / "config.json"))
    parser.add_argument("--cache", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--out", default=str(RESEARCH_DIR / "out"))
    parser.add_argument("--unblind", action="store_true", help="include the holdout window and write the published files")
    parser.add_argument("--publish", default=str(REPO), help="repository root: the published files are written under it and the parity check reads its factor study")
    args = parser.parse_args(argv)
    config = load_config(Path(args.config))
    publish = Path(args.publish)
    say("Loading the panel")
    study = open_study(config, Path(args.cache), Path(args.out), Path(args.config).resolve().parent)

    if args.command == "check":
        say(f"Integrity: no problems. {json.dumps(study.integrity)}")
        table, parity = parity_check(study, publish)
        for row in table:
            say(f"  {row['factor']:11s} h={row['days']:3d}  published IC {row['published']['ic']:+.4f}  reproduced {row['reproduced']['ic']:+.4f}  {'ok' if row['match'] else 'DIFFERENT'}")
        say("Parity with lib/factor-research.json: " + {True: "ok", False: "FAILED", None: "not run"}[parity["ok"]])
        return 1 if parity["ok"] is False else 0

    evidence, long_term = run_research(study, args.unblind, publish)
    print_table(evidence)
    evidence = round_floats(evidence)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    stage = "final" if args.unblind else "main"
    (Path(args.out) / f"ml-research-{stage}.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    if args.unblind and long_term is not None:
        long_term = {**round_floats({key: value for key, value in long_term.items() if key != "candidates"}), "candidates": round_floats(long_term["candidates"], 4)}
        for folder in ("lib", "docs"):
            (publish / folder).mkdir(parents=True, exist_ok=True)
        (publish / "lib" / "ml-research.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
        (publish / "lib" / "long-term.json").write_text(dump_long_term(long_term), encoding="utf-8", newline="\n")
        (publish / "docs" / "ml-model.md").write_text(render_report(evidence, long_term), encoding="utf-8", newline="\n")
        say("Wrote lib/ml-research.json, lib/long-term.json and docs/ml-model.md")
    else:
        say(f"Wrote {Path(args.out) / 'ml-research-main.json'} (the holdout window was not evaluated)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
