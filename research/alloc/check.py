import json, os, numpy as np, pandas as pd
from load import load
cfg = json.load(open(os.path.join(os.path.dirname(__file__), "config.json")))
for k, v in cfg["sleeves"].items():
    e, p = load(v["etf"]), load(v["proxy"])
    re, rp = e.pct_change(), p.pct_change()
    j = pd.concat([re, rp], axis=1, join="inner").dropna()
    # monthly correlation in overlap
    me = (1+re).resample("ME").prod()-1; mp = (1+rp).resample("ME").prod()-1
    jm = pd.concat([me, mp], axis=1, join="inner").dropna()
    print(f"{k:9s} {v['etf']}/{v['proxy']:8s} etf from {e.index[0].date()} proxy from {p.index[0].date()} maxabs etf {re.abs().max():.3f} proxy {rp.abs().max():.3f} @ {rp.abs().idxmax().date()} | monthly corr {jm.corr().iloc[0,1]:.3f} ann ret etf {(1+jm.iloc[:,0]).prod()**(12/len(jm))-1:.3%} proxy {(1+jm.iloc[:,1]).prod()**(12/len(jm))-1:.3%}")
irx = load("^IRX", "c"); print("IRX", irx.describe()[["min","max"]].to_dict(), irx.index[0].date())
