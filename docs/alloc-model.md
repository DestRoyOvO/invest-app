# Monthly allocation experiment (alloc v2)

The long-term page's "Monthly allocation · experiment" panel (`components/long-term/AllocationPanel.tsx`, `lib/alloc-model.ts`) shows a monthly asset-allocation rule over ten ETFs and its paper record against 60/40. It is an experiment and not advice: the first version of the rule failed the test fixed for it in advance, and the version shown was changed after that test's holdout years had been seen. The study is in [research/alloc/](../research/alloc/README.md).

## 中文摘要

- 长期持有页的“月度配置 · 实验中”面板展示一个按月调整的大类资产配置规则，以及它从 2026-12-07 固定之后相对 60/40 的模拟盘表现。
- 规则（v2）：十只大类资产 ETF，现金用 BIL。每类资产 1、3、6、12 个月的收益有几个跑赢现金，就得到几分之几的趋势票；权重与票数乘以 1 / 波动率（63 个交易日）成正比；整体按 63 日协方差缩放到 10% 的年化波动，仓位不超过 100%，其余放现金。月末收盘决定，下一个交易日收盘执行，单边成本 0.1%。
- 证据：第一版（只看 12 个月趋势，单类资产上限 30%）在事先固定的留出期（2020 至 2026 年）没有通过检验：年化 4.7%、夏普 0.23，同期 60/40 为 8.7%、0.51。v2 是看过留出期之后才改的，它的回测（2020 至 2026 年年化 5.0%）不能当作证据。
- 唯一干净的检验是 2026-12-07 之后的模拟盘。规则冻结在 `lib/alloc-model.ts`；要改规则，就必须换一个新的固定日期，记录从头算起。
- 这是公开透明的实验，不构成投资建议。

## The rule, frozen on 2026-12-07

| | |
|---|---|
| Sleeves | US large caps (SPY), US small caps (IWM), developed ex-US (EFA), emerging markets (EEM), US real estate (VNQ), long Treasuries (TLT), 7-10 year Treasuries (IEF), corporate bonds (LQD), gold (GLD), commodities (DBC). Cash is BIL. |
| Decision | At the close of the last session of each month, from adjusted daily closes up to that session. |
| Execution | At the close of the next session. |
| Trend votes | For each sleeve, the share of its 21, 63, 126 and 252-session returns that beat BIL's return over the same sessions (0, 1/4, 1/2, 3/4 or 1). |
| Weights | Proportional to votes times 1 / volatility (63 daily returns, annualized), over the sleeves with a year of history. A sleeve with no vote is not held. |
| Risk scaling | The weights are scaled so that the book's forecast volatility (the 63-session covariance of the held sleeves) is 10% a year, with at most 100% of the value invested. The rest is in BIL; when no sleeve has a vote, everything is. |
| Costs | 0.1% of the value traded, per side, at every rebalance. |
| Benchmark | 60% SPY and 40% IEF, rebalanced on the same sessions with the same costs. |

`ALLOC_RULES`, `ALLOC_SLEEVES` and `PAPER_START` in `lib/alloc-model.ts` hold these values. Changing any of them makes the record so far meaningless, so a change needs a new `PAPER_START`.

## What the panel shows

- **This month's weights.** The target of the last completed month end, with each sleeve's trend votes. A month end counts as completed once the next month has a session.
- **The paper record.** The growth of the model and of 60/40 since the book was formed: at the close of the session after the first month end on or after `PAPER_START` (the month end is 2026-12-31, so the book forms on the first session of January 2027). The panel prints both total returns and both maximum drawdowns. Until that session exists it says when the record starts.
- **Where the numbers come from.** `/api/history` for the eleven funds over five years, on every visit; nothing is stored. A session one fund has no bar for counts as a day without a move for that fund. When a fund has no price history at all in the answer, the panel shows an error instead of weights from a partial universe.

Two limits of computing the record on each visit: Yahoo recomputes adjusted closes when a dividend is paid, so a past figure can move in its last decimal; and the five-year history reaches a year before the start only until early 2031, after which the record would have to be stored or the range extended.

## Evidence

Settings pinned before any result (`research/alloc/config.json`): ten sleeves, each ETF spliced onto an index fund or index before it listed; main window 2001-2019, holdout 2020 to 2026-11; costs of 10 basis points per side. After costs:

| Rule | Window | Annual return | Sharpe | Maximum drawdown |
|---|---|---:|---:|---:|
| Equal weight | 2001-2019 | 7.7% | 0.59 | -36.3% |
| 60/40 | 2001-2019 | 6.7% | 0.55 | -32.2% |
| v1 (12-month trend, 30% cap) | 2001-2019 | 7.1% | 0.76 | -18.6% |
| Equal weight | 2020-2026 | 7.0% | 0.39 | -22.2% |
| 60/40 | 2020-2026 | 8.7% | 0.51 | -21.2% |
| v1 | 2020-2026 | 4.7% | 0.23 | -16.9% |
| v2 (in-sample, not a test) | 2020-2026 | 5.0% | 0.27 | -16.1% |

v1 failed all three conditions of its adoption rule on the holdout, and the Ridge and LightGBM variants did worse. It lost less in slow bear markets (2008: +5.4% against -18.1% for equal weight; 2022: -9.2% against -16.6% for 60/40) and lagged in V-shaped recoveries (2020, 2023). v2 answers two things seen in that holdout, a single lookback that flips and a cap that forced cash, which is exactly why its backtest over those years proves nothing.

`research/alloc/parity.py` writes v2's targets for the last 30 month ends from the ETF-only data; the TypeScript in `lib/alloc-model.ts` matched them to within 1e-6, and `lib/alloc-model.test.ts` covers the rule on synthetic prices (no look-ahead, the cap at 100%, the paper book's arithmetic).
