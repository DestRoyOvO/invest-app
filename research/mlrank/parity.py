"""Reproduces the app's published factor study with this package's code and data.

`npm run research` (TypeScript, lib/research.ts) tested five style factors and their composite on the app's 78 stocks
and committed the result to lib/factor-research.json. Recomputing those rank ICs here, from this package's own
download, features, forward returns and statistics, is an end-to-end check of all four: two implementations and two
downloads must tell the same story. Small differences remain because Yahoo recomputes adjusted closes on every
request and the two downloads are days apart.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np

from .data import Constituent, Panel, build_panel
from .features import FEATURE_INDEX, STYLE_FACTORS, compute_features
from .labels import forward_returns
from .stats import spearman, t_test

#: The app's factor keys and this package's feature names.
APP_FACTORS = {"momentum": "mom_12_1", "reversal": "rev_1m", "high52": "high52", "volatility": "vol_63", "beta": "beta_252"}


def app_universe(universe_ts: Path) -> list[str]:
    """The stock symbols of lib/universe.ts (the `stocks: [...]` list of every sector)."""
    text = Path(universe_ts).read_text(encoding="utf-8")
    symbols: list[str] = []
    for block in re.findall(r"stocks:\s*\[([^\]]*)\]", text):
        symbols.extend(re.findall(r'"([A-Z0-9.\-]+)"', block))
    return symbols


def study(panel: Panel, window_from: str, horizons: list[int], min_stocks: int) -> dict[tuple[str, int], dict[str, Any]]:
    """Mean rank IC of each style factor and of their composite on non-overlapping dates, as lib/research.ts."""
    k0 = panel.index_of(window_from)
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for h in horizons:
        ks = np.arange(k0, panel.n_sessions - h, h)
        raw = compute_features(panel, ks)
        returns = forward_returns(panel, ks, h)
        signed = {key: STYLE_FACTORS[name] * raw[:, :, FEATURE_INDEX[name]] for key, name in APP_FACTORS.items()}
        complete = np.all([np.isfinite(values) for values in signed.values()], axis=0)
        composite = np.full(returns.shape, np.nan)
        for d in range(ks.size):
            members = np.flatnonzero(complete[d])
            if members.size < min_stocks:
                continue
            total = np.zeros(members.size)
            for values in signed.values():
                total += (values[d, members] - values[d, members].mean()) / values[d, members].std(ddof=1)
            composite[d, members] = total / len(signed)
        for key, values in {**signed, "composite": composite}.items():
            ics = []
            for d in range(ks.size):
                have_return = np.isfinite(returns[d])
                if have_return.sum() < min_stocks:
                    continue
                rows = have_return & np.isfinite(values[d])
                if rows.sum() < min_stocks:
                    continue
                ic = spearman(values[d, rows], returns[d, rows] - returns[d, have_return].mean())
                if ic is not None:
                    ics.append(ic)
            test = t_test(ics)
            out[(key, h)] = {"dates": test.n if test else 0, "ic": test.mean if test else None, "t": test.t if test else None}
    return out


def compare(constituents: list[Constituent], cache_dir: Path, repo: Path, *, market: str, extra: list[str], data_from: str, tolerance: float = 0.01) -> tuple[list[dict[str, Any]], bool]:
    """Rows of (factor, horizon, published, reproduced) for the horizons both studies can share, and whether every
    reproduced IC is within `tolerance` of the published one on the same number of dates."""
    published = json.loads((repo / "lib" / "factor-research.json").read_text(encoding="utf-8"))
    config = json.loads((repo / "scripts" / "evaluation.config.json").read_text(encoding="utf-8"))["factors"]
    wanted = set(app_universe(repo / "lib" / "universe.ts"))
    rows = [row for row in constituents if row.symbol in wanted]
    panel = build_panel(rows, cache_dir, market=market, extra=extra, data_from=data_from, data_to=config["window"]["to"])
    horizons = [h for h in config["horizons"] if h >= 21]
    ours = study(panel, config["window"]["from"], horizons, config["minStocksPerDate"])
    table = []
    ok = len(rows) == len(wanted)
    for factor in published["factors"]:
        if factor["key"] not in ours and (factor["key"], horizons[0]) not in ours:
            continue
        for result in factor["results"]:
            key = (factor["key"], result["days"])
            if key not in ours:
                continue
            mine = ours[key]
            close = mine["ic"] is not None and abs(mine["ic"] - result["ic"]) <= tolerance and mine["dates"] == result["dates"]
            ok &= close
            table.append({"factor": factor["key"], "days": result["days"], "published": {"dates": result["dates"], "ic": result["ic"], "t": result["t"]}, "reproduced": mine, "match": close})
    return table, bool(ok) and len(table) > 0
