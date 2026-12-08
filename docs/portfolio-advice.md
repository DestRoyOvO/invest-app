# Portfolio advice (the Advice tab)

The portfolio page's Advice tab (`/portfolio?tab=advice`, `lib/portfolio-advice.ts`) turns the holdings' measured risk into suggestions about sizing and concentration. It does not forecast returns: the return signals the app has tested did not pass (docs/evaluation.md, docs/ml-model.md), while volatility, beta and correlation forecast well (docs/factor-research.md; trailing one-year volatility ranks next year's with a mean rank correlation of 0.76).

## 中文摘要

- “建议”标签把持仓的风险数字变成具体操作：哪只占比过大、哪只风险远超市值占比、哪两只其实是同一笔押注、整体 Beta 和波动是否过高、持仓是否过于集中。
- 等风险再平衡：如果希望每个持仓承担大致相同的风险，权重按 1 / 波动率分配；只列出变动至少 5 个百分点的持仓，并给出金额。
- 个股给出“一年内从高点跌 30% 以上”的历史频率：同一波动五分位的标普 500 成分股，2000 至 2025 年为 13% 到 47%。
- “让 AI 解读”把同样的事实交给 AI 助手用通俗语言解释；AI 只解释，不产生建议。
- 阈值事先固定、不拟合任何数据；不构成投资建议。

## Checks

Each threshold is a fixed rule of thumb, not fitted to returns (`ADVICE_RULES`):

| Check | Raised when | Why |
|---|---|---|
| Weight | one holding is above 25% of value | one company's bad year becomes the portfolio's |
| Share of risk | one holding carries above 35% of the variance (Euler allocation, the Risk tab) | trimming it lowers the swings the most per dollar sold |
| Pair | two holdings correlate at 0.8 or more and hold 30% or more together | they behave as one position |
| Beta | the holdings' 1-year daily beta to SPY is above 1.3 | a 10% fall in SPY has meant a fall of 13% or more |
| Volatility | annualized volatility above 25% | SPY's long-run average is about 19% |
| Effective positions | 1 / sum of squared weights below 5 | value sits in a few names |
| Deep drawdown | the value-weighted chance of a 30% fall within a year, over the single stocks, is 35% or more | the table below |

## Equal-risk rebalance

Weights proportional to 1 / volatility (trailing one year of daily returns, the Risk tab's figure) over the analyzed holdings with a volatility. A line is listed as Trim or Add when the equal-risk weight differs from today's by at least 5 percentage points; the amount is that difference times the analyzed value. This ignores correlation on purpose: inverse volatility needs no covariance estimate and is the usual first step towards risk parity.

## A 30% fall within a year

From the long-term page's study (research/mlrank/risk.py, lib/long-term.json): S&P 500 constituents on 310 dates from 2000 to 2025, grouped by the quintile of their trailing one-year volatility. A stock on the tab is placed in a quintile by today's quintile edges and shown that quintile's share of stocks that fell 30% or more from a peak within the next 252 sessions (13% for the calmest fifth, 47% for the most volatile). Funds, crypto and other assets show no figure: the table describes single stocks. `lib/portfolio-advice.test.ts` checks that the copied table equals lib/long-term.json.
