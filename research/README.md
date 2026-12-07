# research: the ML ranking study

Offline research behind the factor lab's ML panel and the long-term page. It asks one question and answers it with rules fixed in advance: can a model fitted on prices and volume rank S&P 500 stocks by their next months' return? The result, with every table, is in [docs/ml-model.md](../docs/ml-model.md); the app reads `lib/ml-research.json` and `lib/long-term.json`.

本目录是离线研究：只用价量数据的排序模型能不能给标普 500 成分股的未来收益排序。规则事先写在 `config.json` 里，结果见 [docs/ml-model.md](../docs/ml-model.md)（含中文摘要），应用读取的是 `lib/ml-research.json` 和 `lib/long-term.json`。

Nothing here runs when the app runs. The Docker image does not contain this folder.

## What is where

| Path | What it holds |
|---|---|
| `config.json` | Every setting, pinned before the results: universe, grid, horizons, windows, models, the primary test, costs. Its `changes` list records anything altered later: when, why, and whether the holdout had been seen by then. |
| `universe/sp500.json` | The constituent list, written by `npm run ml:universe` (Wikipedia, with the date each stock joined the index). |
| `mlrank/data.py` | Bars from the cache, the close as it traded (split events multiplied back), integrity checks, the calendar-aligned panel. |
| `mlrank/features.py` | 29 dimensionless features; the five style factors follow `lib/factors.ts` to the letter. |
| `mlrank/labels.py` | Forward returns (next open to the close h sessions later) and ranked excess returns. |
| `mlrank/models.py`, `walkforward.py` | Ridge and LightGBM, and the purged walk-forward that picks each one's hyperparameter inside the training window. |
| `mlrank/evaluate.py`, `stats.py` | Rank IC and everything around it, in the design of `lib/research.ts`; the adoption rule. |
| `mlrank/diagnostics.py` | What the fitted score buys and where its IC comes from (added after the main window was seen; no part of the rule). |
| `mlrank/portfolio.py` | A diversified basket built from a ranking, marked to market daily. |
| `mlrank/risk.py`, `core.py` | What the long-term page shows: a year's risk by volatility quintile, each stock's risk profile, an index fund's every holding period. |
| `mlrank/parity.py` | Recomputes the app's published factor ICs (`lib/factor-research.json`) with this code and data. |
| `mlrank/report.py`, `run.py` | The report and the command line. |
| `tests/` | `python -m pytest`: statistics against scipy, no look-ahead in features and labels, purging, reproducible fits, the whole command line on a synthetic market. |
| `out/` | Cached walk-forward predictions and logs (not committed). |

## Run it

```
npm run ml:universe                 # constituents -> research/universe/sp500.json
npm run ml:bars                     # daily bars -> ~/.cache/investseek/research-bars (about 500 symbols, a few minutes)

cd research
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # macOS and Linux: .venv/bin/pip
.venv/Scripts/python -m pytest
.venv/Scripts/python -m mlrank.run check          # integrity of the bars, parity with the app's factor study
.venv/Scripts/python -m mlrank.run research       # the study on the main window; the holdout stays blind
.venv/Scripts/python -m mlrank.run research --unblind   # adds the holdout and writes the published files
```

The bars live outside the repository. `npm run ml:bars` stores a chart only when the symbol in Yahoo's answer is the symbol it asked for, and compares every symbol's last close with a live quote; `mlrank.run` then stops on one ticker's prices under another name, stale files, gaps or near-duplicate series. The notebooks this replaces trained on files that held other tickers' prices, which is why the checks exist.

Each cache file also holds the symbol's split events, from the same answer as its bars. Yahoo divides every past price by the splits that came later: NVDA's close of 2016-04-14 reads 0.92 dollars after its two later splits (4 for 1 and 10 for 1), and the stock traded at 36.84 that day. The 1-dollar price floor therefore reads the close as traded (`Panel.raw_close`: the split-adjusted close times the listed splits that came later); the features and labels use the adjusted series, where a split leaves no jump. A cache file without the events is refused, and `npm run ml:bars` downloads it again; the download refuses an answer that no longer lists a split the cache file holds, or that holds one it cannot read.

The list is not always all of it. Yahoo also scales a few histories for a spin-off without listing any event: in the cache of 2026-11-11, BX before 2015-10-01 (by 1.019), HWM before 2020-04-01 (by 1.304) and CCI before 2002-05-29 (by 1.031), whose closes with the listed splits undone are that much under the traded price. No list can undo this, so the run looks for it: since April 2001 a close is a whole cent, and `check_integrity` lists every symbol with more than 20 closes off the cent grid, with its lowest such close. None of the three comes near 1 dollar (the lowest is 3.80), so no floor decision turns on it; a stock listed there with a close near the floor would need a look by hand. The same check catches a listed event the prices were never adjusted for, which the check on the size of the move at the event sees only for ratios beyond 1.3.

After a new download, set `data.to` in `config.json` to the last completed session. The data hash and the config hash in every output say which bars and which settings produced it.

## Rules of the study

- **Settings first.** `config.json` was written before any model result. A later change goes into its `changes` list with the date, the stage, the reason and `holdoutSeen` (had the holdout been evaluated by then), and every window it touched counts as seen. The report prints the list under its verdict. Two entries so far: the point-in-time condition for adoption (after the main-window results, before the holdout) and the price floor read from the as-traded close (after the holdout).
- **One primary test.** LightGBM at 63 sessions, mean rank IC on non-overlapping out-of-sample dates. Every other model-horizon cell is secondary and adjusted together.
- **A holdout that is looked at once.** `research` without `--unblind` never evaluates it. It has been evaluated now and computed again after the price-floor fix; in between, the scratch run without a floor that the change list quotes read it as well. The report says so in its summary, design, survivorship, holdout, basket and limitations sections. Changing features, labels or models from here makes it a window the model was tuned on; a better model needs a new holdout that is set aside first and waited for.
- **Adoption needs a point-in-time universe.** The universe is today's index members. A ranking that meets the rule on it is recorded and not shown in the app, because a universe of survivors can produce the same result with no foresight at all (see the survivorship section of the report). `universe.pointInTime` in `config.json` is what the adoption condition reads.
- **The report is generated.** `docs/ml-model.md` is a pure function of the two JSON files; `tests/test_report.py` renders them again and compares. Edit `mlrank/report.py`, not the document.

## What would change the verdict

A universe that includes the companies that left the index (removed, acquired, delisted), so that a stock's presence in the data no longer depends on what happened to it later. Yahoo does not serve delisted histories; a survivorship-free source does (CRSP, Norgate, Sharadar and similar). With such a source: build the universe file with a `dateRemoved` per stock, set `universe.pointInTime` to true, pin new windows with a fresh holdout, and run the same rule.
