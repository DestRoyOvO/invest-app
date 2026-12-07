"""The model ladder: a ridge regression and a small gradient-boosted tree ensemble.

The first rung, the equal-weight composite of five style factors, is not fitted at all (features.composite_score).
Each fitted rung has one hyperparameter that the walk-forward picks inside the training window (the ridge penalty,
the number of trees); everything else is pinned in research/config.json before any result. A rung earns its place
only by beating the one below it out of sample.

A spec exposes a "path": one fit that can predict at every candidate value, so the inner validation costs one fit
per refit rather than one per candidate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import numpy as np
from sklearn.linear_model import Ridge


@dataclass(frozen=True)
class RidgeSpec:
    """Ridge regression of the ranked label on the ranked features, without an intercept (both are centred)."""

    alphas: tuple[float, ...]
    name: str = "ridge"

    def candidates(self) -> tuple[float, ...]:
        """From the strongest penalty to the weakest; a tie in validation goes to the stronger one."""
        return tuple(sorted(self.alphas, reverse=True))

    def fit_path(self, x: np.ndarray, y: np.ndarray) -> dict[float, Ridge]:
        return {alpha: Ridge(alpha=alpha, fit_intercept=False).fit(x, y) for alpha in self.candidates()}

    def predict_path(self, path: dict[float, Ridge], x: np.ndarray, candidate: float) -> np.ndarray:
        return path[candidate].predict(x)

    def fit_final(self, x: np.ndarray, y: np.ndarray, candidate: float) -> Ridge:
        return Ridge(alpha=candidate, fit_intercept=False).fit(x, y)

    def predict_final(self, model: Ridge, x: np.ndarray) -> np.ndarray:
        return model.predict(x)

    def importance(self, model: Ridge, names: tuple[str, ...]) -> list[dict[str, Any]]:
        total = float(np.abs(model.coef_).sum()) or 1.0
        return [{"name": name, "share": float(abs(c)) / total, "sign": int(np.sign(c))} for name, c in zip(names, model.coef_)]


@dataclass(frozen=True)
class LgbmSpec:
    """Gradient-boosted trees (LightGBM) on the ranked label with squared error.

    The trees are kept small and heavily regularized because the labels are almost all noise; the notebooks this
    replaces used 127 leaves with 25 rows per leaf and stopped early on the fold they then scored. Here the number of
    trees is the only choice made from data, on a validation slice inside the training window, and the final model
    averages several seeds.
    """

    params: dict[str, Any]
    rounds: tuple[int, ...]
    seeds: tuple[int, ...]
    name: str = "lgbm"
    threads: int = 4
    fixed: dict[str, Any] = field(default_factory=lambda: {"objective": "regression", "verbose": -1, "deterministic": True, "force_row_wise": True})

    def candidates(self) -> tuple[int, ...]:
        """From the fewest trees to the most; a tie in validation goes to the smaller model."""
        return tuple(sorted(self.rounds))

    def _params(self, seed: int) -> dict[str, Any]:
        return {**self.params, **self.fixed, "num_threads": self.threads, "seed": seed, "bagging_seed": seed, "feature_fraction_seed": seed, "data_random_seed": seed}

    def fit_path(self, x: np.ndarray, y: np.ndarray) -> lgb.Booster:
        return lgb.train(self._params(self.seeds[0]), lgb.Dataset(x, label=y, free_raw_data=False), num_boost_round=max(self.rounds))

    def predict_path(self, path: lgb.Booster, x: np.ndarray, candidate: int) -> np.ndarray:
        return path.predict(x, num_iteration=candidate)

    def fit_final(self, x: np.ndarray, y: np.ndarray, candidate: int) -> list[lgb.Booster]:
        return [lgb.train(self._params(seed), lgb.Dataset(x, label=y, free_raw_data=False), num_boost_round=candidate) for seed in self.seeds]

    def predict_final(self, model: list[lgb.Booster], x: np.ndarray) -> np.ndarray:
        return np.mean([booster.predict(x) for booster in model], axis=0)

    def importance(self, model: list[lgb.Booster], names: tuple[str, ...]) -> list[dict[str, Any]]:
        gain = np.mean([booster.feature_importance(importance_type="gain") for booster in model], axis=0)
        total = float(gain.sum()) or 1.0
        return [{"name": name, "share": float(g) / total} for name, g in zip(names, gain)]


def build_specs(models: dict[str, Any]) -> dict[str, RidgeSpec | LgbmSpec]:
    """The fitted rungs from the "models" block of research/config.json."""
    ridge = models["ridge"]
    lgbm = models["lgbm"]
    return {
        "ridge": RidgeSpec(alphas=tuple(float(a) for a in ridge["alphas"])),
        "lgbm": LgbmSpec(params=dict(lgbm["params"]), rounds=tuple(int(r) for r in lgbm["rounds"]), seeds=tuple(int(s) for s in lgbm["seeds"]), threads=int(lgbm.get("threads", 4))),
    }
