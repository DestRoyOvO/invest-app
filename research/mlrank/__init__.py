"""Offline research for a cross-sectional stock-ranking model (see research/README.md).

The package reads daily bars from the cache that `npm run ml:bars` fills, builds point-in-time features and labels,
trains a ladder of models in a purged walk-forward and tests them with the rules pinned in research/config.json. It
writes the evidence the app shows (lib/ml-research.json, lib/long-term.json) and docs/ml-model.md.
"""

MODEL_NAME = "ml-rank"
MODEL_VERSION = "1.0"
