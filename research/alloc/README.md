# research/alloc: the monthly asset-allocation study

Offline study behind the long-term page's "Monthly allocation · experiment" panel (`lib/alloc-model.ts`). Nothing here runs in the app.

本目录是月度资产配置模型的离线研究。结论：第一版在事先固定的留出期（2020 至 2026 年）没有通过检验；第二版在看过留出期之后修改，于 2026-12-07 固定，只能靠之后的模拟盘检验。

## Question and design

Can a trend and volatility rule over ten asset classes (US large and small caps, developed ex-US, emerging markets, US REITs, long and 7-10 year Treasuries, corporate bonds, gold, commodities) beat simple holding after costs? Asset-class ETFs do not delist, so this question, unlike the stock ranking in `research/mlrank`, has no survivorship problem.

Everything was pinned in `config.json` before any result: sleeves (each ETF spliced onto an index mutual fund or index before it listed), month-end rebalancing applied one session later, 10 bps per side, the candidates, the windows (main 2001-2019, holdout 2020-2026-11) and the adoption rule.

## Results (v1, `bt.py`)

| Candidate | Window | Annual return | Volatility | Sharpe | Max drawdown |
|---|---|---:|---:|---:|---:|
| Equal weight | main | 7.7% | 11.2% | 0.59 | -36.3% |
| 60/40 | main | 6.7% | 10.2% | 0.55 | -32.2% |
| Rules | main | 7.1% | 7.6% | 0.76 | -18.6% |
| Ridge | main | 5.8% | 6.9% | 0.65 | -22.1% |
| LightGBM | main | 7.0% | 6.6% | 0.84 | -18.0% |
| Equal weight | holdout | 7.0% | 12.0% | 0.39 | -22.2% |
| 60/40 | holdout | 8.7% | 12.0% | 0.51 | -21.2% |
| Rules | holdout | 4.7% | 9.7% | 0.23 | -16.9% |
| Ridge | holdout | 4.0% | 9.2% | 0.17 | -19.3% |
| LightGBM | holdout | 3.0% | 9.0% | 0.05 | -20.9% |

The rules version failed all three holdout conditions (drawdown at most 2/3 of equal weight's, return at most 2 points below it, Sharpe not below 60/40's); the ML versions did worse. It cut losses in slow bear markets (2008 +5.4% against -18.1% for equal weight; 2022 -9.2% against -16.6% for 60/40) and lagged in V-shaped recoveries (2020, 2023). The 30% cap per sleeve pushed the book into cash whenever only one or two sleeves trended.

## v2 (`v2.py`), frozen 2026-12-07

Trend signal = share of the 1, 3, 6 and 12-month returns over cash that are positive; no cap per sleeve; otherwise as v1. Backtest: main 7.3% a year, Sharpe 0.83, max drawdown -14.1%; 2020-2026 5.0%, Sharpe 0.27, drawdown -16.1%, still behind 60/40. These numbers are in-sample for 2020-2026 and are not evidence. `lib/alloc-model.ts` implements v2 for the app; `parity.py` writes the targets of the last 30 month ends from the ETF-only data, and the TypeScript matched them to within 1e-6.

## Run it

```
node research/alloc/fetch.mjs                     # Yahoo bars -> out/alloc/bars (gitignored)
cd research/alloc
python check.py                                   # proxies against their ETFs
python bt.py main holdout                         # v1, both windows
python v2.py                                      # v2
```

Needs pandas, numpy, scikit-learn and lightgbm. `ALLOC_BARS` overrides the bar folder.
