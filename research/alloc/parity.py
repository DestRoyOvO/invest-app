import json, numpy as np, pandas as pd
from load import load
import bt
from v2 import construct_v2
SY = {"us_large":"SPY","us_small":"IWM","intl_dev":"EFA","em":"EEM","reit":"VNQ","ust_long":"TLT","ust_mid":"IEF","corp":"LQD","gold":"GLD","commod":"DBC"}
cal = load("SPY").index; cal = cal[cal >= "2008-01-01"]
px = pd.DataFrame({s: load(s).reindex(cal) for s in list(SY.values()) + ["BIL"]})
R = px[list(SY.values())].pct_change(fill_method=None); R.columns = list(SY.keys())
cash = px["BIL"].pct_change(fill_method=None).fillna(0)
bt.SLEEVES[:] = list(SY.keys())
ends = bt.month_ends(cal)[:-1]
out = {}
for T in ends[-30:]:
    F = bt.features(R, cash, T)
    # features() uses cash.iloc[-d:] compounding: same as BIL growth
    w = construct_v2(R, T, F)
    out[str(T.date())] = {SY[k]: round(float(v), 6) for k, v in w.items()}
json.dump(out, open("parity-py.json", "w"), indent=0)
json.dump({"dates": [int(pd.Timestamp(d).value // 10**6) for d in cal], "closes": {c: [None if pd.isna(v) else float(v) for v in px[c]] for c in px.columns}}, open("parity-closes.json", "w"))
print(len(out), list(out.items())[-1])
