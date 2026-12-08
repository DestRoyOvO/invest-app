"""Allocation model v2, pinned 2026-12-07 after the v1 holdout was seen. Two changes from v1, both to its construction,
none to the data or the sleeves:
  1. trend signal = share of the 1, 3, 6 and 12-month returns over cash that are positive (0, .25, .5, .75, 1), not the
     12-month sign alone, so one lookback flipping does not empty a sleeve;
  2. no 30% cap per sleeve (the cap pushed the book into cash whenever only one or two sleeves trended).
Weights: signal * (1 / 63-session vol), normalized over all eligible sleeves so a sleeve with signal 1 everywhere gives
inverse-vol weights; book scaled to 10% forecast vol, never above 100%; rest in cash.
Its backtest is in-sample for 2020-2026 (v1's holdout was seen before these changes); the only clean test is forward,
from the first month end after 2026-12-07."""
import json, numpy as np, pandas as pd
import bt
from bt import build, month_ends, features, simulate, metrics, SLEEVES

def construct_v2(R, T, F):
    sig = sum((F[c] > 0).astype(float) for c in ("r1", "r3", "r6", "r12")) / 4
    h = R.loc[:T, list(F.index)].iloc[-63:]
    vol = h.std() * np.sqrt(252)
    raw = sig * (1 / vol)
    full = (1 / vol).sum()
    w = raw / full
    w = w[w > 0]
    if w.empty: return w
    cov = h[w.index].cov().values * 252
    pv = float(np.sqrt(w.values @ cov @ w.values))
    gross = w.sum()
    s = min(1.0 / gross, 0.10 / pv) if pv > 0 else 1.0 / gross
    return w * s

if __name__ == "__main__":
    R, cash = build()
    ends = [T for T in month_ends(R.index) if T >= pd.Timestamp("1987-01-01")]
    tg = {}
    for T in ends:
        F = features(R, cash, T)
        if len(F): tg[T] = construct_v2(R, T, F)
    r, turn = simulate(R, cash, ends, tg)
    W = {"main": ["2001-01-01", "2019-12-31"], "2020-2026 (in-sample)": ["2020-01-01", "2026-11-30"], "all": ["2001-01-01", "2026-11-30"]}
    for k, (a, b) in W.items():
        m = metrics(r, cash, a, b, turn)
        print(k, {x: round(float(v), 4) for x, v in m.items()})
    y = (1 + r).groupby(r.index.year).prod() - 1
    print((y.loc[2018:] * 100).round(1).to_string())
    last = list(tg)[-1]; print(last.date(), tg[last].round(3).to_dict())
    pd.to_pickle((r, tg), "v2.pkl")
