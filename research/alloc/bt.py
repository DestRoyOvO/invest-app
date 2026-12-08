import json, os, sys, numpy as np, pandas as pd
from sklearn.linear_model import Ridge
from load import load
CFG = json.load(open(os.path.join(os.path.dirname(__file__), "config.json")))
SLEEVES = list(CFG["sleeves"])
COST = CFG["costs_bps_per_side"] / 1e4

def build():
    cal = load("VFINX").index
    cal = cal[cal >= "1986-01-01"]
    rets = {}
    for k, v in CFG["sleeves"].items():
        e = load(v["etf"]).reindex(cal); p = load(v["proxy"]).reindex(cal).ffill(limit=3)
        re, rp = e.pct_change(fill_method=None), p.pct_change(fill_method=None)
        r = re.where(re.notna(), rp)
        rets[k] = r
    R = pd.DataFrame(rets)
    irx = load("^IRX", "c").reindex(cal).ffill()
    cash = (irx.shift(1) / 100 / 252).fillna(0)
    return R, cash

def month_ends(idx):
    s = pd.Series(idx, index=idx)
    return list(s.groupby([idx.year, idx.month]).last())

def features(R, cash, T):
    """Per-sleeve features using data up to and including session T."""
    h = R.loc[:T]
    c = cash.loc[:T]
    out = {}
    for k in SLEEVES:
        r = h[k]
        n = r.notna().sum()
        if n < 252 or pd.isna(r.iloc[-1]):
            continue
        px = (1 + r.fillna(0)).cumprod()
        f = {}
        for m, d in (("r1", 21), ("r3", 63), ("r6", 126), ("r12", 252)):
            f[m] = px.iloc[-1] / px.iloc[-1 - d] - 1 - ((1 + c.iloc[-d:]).prod() - 1)
        f["v1"] = r.iloc[-21:].std() * np.sqrt(252)
        f["v3"] = r.iloc[-63:].std() * np.sqrt(252)
        me = px.groupby([px.index.year, px.index.month]).last().iloc[-10:]
        f["sma10"] = px.iloc[-1] / me.mean() - 1
        f["dd12"] = px.iloc[-1] / px.iloc[-252:].max() - 1
        out[k] = f
    return pd.DataFrame(out).T

def construct(R, T, held):
    if not held:
        return pd.Series(dtype=float)
    h = R.loc[:T, held].iloc[-63:]
    vol = h.std() * np.sqrt(252)
    w = (1 / vol) / (1 / vol).sum()
    cap = 0.30
    for _ in range(20):
        over = w > cap + 1e-12
        if not over.any(): break
        excess = (w[over] - cap).sum(); w[over] = cap
        under = ~over & (w < cap)
        if not under.any(): break
        w[under] += excess * w[under] / w[under].sum()
    cov = h.cov().values * 252
    pv = np.sqrt(w.values @ cov @ w.values)
    s = min(1.0, 0.10 / pv) if pv > 0 else 1.0
    return w * s

def label_matrix(R, cash, ends):
    """Return over cash from the session after ends[i] to the session after ends[i+1]."""
    idx = R.index
    rows = {}
    for i in range(len(ends) - 1):
        a = idx.get_loc(ends[i]) + 1; b = idx.get_loc(ends[i + 1]) + 1
        if b >= len(idx): break
        seg = R.iloc[a + 1:b + 1]; cseg = cash.iloc[a + 1:b + 1]
        rows[ends[i]] = (1 + seg).prod(min_count=1) - 1 - ((1 + cseg).prod() - 1)
    return pd.DataFrame(rows).T

def ml_design(F):
    X = F.copy()
    rk = F.rank(pct=True) - 0.5
    rk.columns = [c + "_rk" for c in F.columns]
    return pd.concat([X, rk], axis=1)

def ml_predictions(R, cash, ends, feats, labels, kind):
    preds = {}
    months = [T for T in ends if T in feats]
    model, fitted_at = None, None
    for j, T in enumerate(months):
        # training months: label must have ended by T (label of month t ends at session after next month end)
        train = [t for t in months[:j] if t in labels.index and months.index(t) <= j - 2]
        if len(train) < 60:
            continue
        if fitted_at is None or months.index(T) - months.index(fitted_at) >= 12:
            def stack(ms):
                Xs, ys = [], []
                for t in ms:
                    X = ml_design(feats[t]); y = labels.loc[t].reindex(X.index)
                    ok = y.notna(); Xs.append(X[ok]); ys.append(y[ok])
                return pd.concat(Xs), pd.concat(ys)
            Xtr, ytr = stack(train)
            inner_tr, inner_va = train[:-37], train[-36:]
            Xa, ya = stack(inner_tr); Xb, yb = stack(inner_va)
            mu, sd = Xtr.mean(), Xtr.std().replace(0, 1)
            mua, sda = Xa.mean(), Xa.std().replace(0, 1)
            if kind == "ridge":
                best = min([1, 10, 100, 1000], key=lambda a: ((Ridge(alpha=a).fit((Xa - mua) / sda, ya).predict((Xb - mua) / sda) - yb) ** 2).mean())
                model = ("ridge", Ridge(alpha=best).fit((Xtr - mu) / sd, ytr), mu, sd)
            else:
                import lightgbm as lgb
                def mk(n): return lgb.LGBMRegressor(n_estimators=n, num_leaves=8, min_child_samples=50, learning_rate=0.05, verbose=-1, random_state=0)
                best = min([50, 100, 200], key=lambda n: ((mk(n).fit(Xa, ya).predict(Xb) - yb) ** 2).mean())
                model = ("lgbm", mk(best).fit(Xtr, ytr), None, None)
            fitted_at = T
        X = ml_design(feats[T])
        kindm, m, mu, sd = model
        p = m.predict((X - mu) / sd) if kindm == "ridge" else m.predict(X)
        preds[T] = pd.Series(p, index=X.index)
    return preds

def simulate(R, cash, ends, targets):
    """targets: {month_end T: Series of risky weights}; applied at close of the session after T."""
    idx = R.index
    apply_at = {idx[idx.get_loc(T) + 1]: w for T, w in targets.items() if idx.get_loc(T) + 1 < len(idx)}
    w = pd.Series(0.0, index=SLEEVES); wc = 1.0
    out, turn = [], []
    started = False
    for t in idx:
        r = R.loc[t].fillna(0)
        if started:
            gross = (w * (1 + r)).sum() + wc * (1 + cash.loc[t])
            ret = gross - 1
            w = w * (1 + r) / gross; wc = wc * (1 + cash.loc[t]) / gross
            out.append((t, ret))
        if t in apply_at:
            tgt = apply_at[t].reindex(SLEEVES).fillna(0)
            tc = 1 - tgt.sum()
            tv = (tgt - w).abs().sum() + abs(tc - wc)
            cost = COST * (tgt - w).abs().sum()
            if started:
                out[-1] = (t, out[-1][1] - cost)
            turn.append((t, (tgt - w).abs().sum()))
            w, wc = tgt, tc; started = True
    return pd.Series(dict(out)), pd.Series(dict(turn))

def metrics(r, cash, a, b, turn):
    r = r.loc[a:b]; c = cash.loc[r.index]
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    ex = r - c
    yr = (1 + r).groupby(r.index.year).prod() - 1
    return {"cagr": eq.iloc[-1] ** (1 / yrs) - 1, "vol": r.std() * np.sqrt(252), "sharpe": ex.mean() / ex.std() * np.sqrt(252),
            "maxdd": (eq / eq.cummax() - 1).min(), "worst_year": yr.min(), "turnover_per_year": turn.loc[a:b].sum() / yrs}

def run(windows):
    R, cash = build()
    ends = [T for T in month_ends(R.index) if T >= pd.Timestamp("1987-01-01")]
    feats = {}
    for T in ends:
        F = features(R, cash, T)
        if len(F): feats[T] = F
    labels = label_matrix(R, cash, ends)
    tg = {"ew": {}, "6040": {}, "rules": {}, "ml_ridge": {}, "ml_lgbm": {}}
    for T, F in feats.items():
        tg["ew"][T] = pd.Series(1 / len(F), index=F.index)
        if {"us_large", "ust_mid"} <= set(F.index):
            tg["6040"][T] = pd.Series({"us_large": 0.6, "ust_mid": 0.4})
        tg["rules"][T] = construct(R, T, [k for k in F.index if F.loc[k, "r12"] > 0])
    for kind in ("ridge", "lgbm"):
        P = ml_predictions(R, cash, ends, feats, labels, kind)
        for T, p in P.items():
            tg["ml_" + kind][T] = construct(R, T, list(p[p > 0].index))
    res, series = {}, {}
    for name, t in tg.items():
        r, turn = simulate(R, cash, ends, t)
        series[name] = r
        res[name] = {w: metrics(r, cash, *windows[w], turn) for w in windows}
    return res, series, tg, feats

if __name__ == "__main__":
    which = sys.argv[1:] or ["main"]
    W = {w: CFG["windows"][w] for w in which}
    res, series, tg, feats = run(W)
    out = {n: {w: {k: round(float(v), 4) for k, v in m.items()} for w, m in d.items()} for n, d in res.items()}
    print(json.dumps(out, indent=1))
    json.dump(out, open(f"result-{'-'.join(which)}.json", "w"), indent=1)
    pd.DataFrame(series).to_pickle(f"series-{'-'.join(which)}.pkl")
    pd.to_pickle(tg, f"targets-{'-'.join(which)}.pkl")
