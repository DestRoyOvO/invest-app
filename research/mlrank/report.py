"""docs/ml-model.md from the two published result objects.

The report is a pure function of lib/ml-research.json and lib/long-term.json as written (rounded), so the document
and the numbers the app reads cannot drift apart: tests/test_report.py renders the committed files again and compares.
Every sentence that states a conclusion is chosen from the numbers it describes.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

MODEL_LABEL = {"composite": "Composite (no fit)", "ridge": "Ridge", "lgbm": "LightGBM"}

CHARACTERISTIC_LABEL = {
    "mom_12_1": "12-1 momentum",
    "rev_1m": "1-month return",
    "high52": "closeness to the 52-week high",
    "vol_252": "volatility",
    "beta_252": "beta",
    "maxdd_252": "deepest fall of the last year",
    "idio_vol_252": "idiosyncratic volatility",
    "dollar_volume_63": "dollar volume",
}


def round_floats(value: Any, digits: int = 5) -> Any:
    """Plain JSON types with non-integers rounded to `digits` decimals (as roundReplacer in scripts/evaluate-signal.ts);
    NaN and infinities become null."""
    if isinstance(value, dict):
        return {str(key): round_floats(item, digits) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [round_floats(item, digits) for item in value]
    if isinstance(value, np.ndarray):
        return [round_floats(item, digits) for item in value.tolist()]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() and abs(number) < 1e15 else round(number, digits)
    return value


def _signed(x: float, digits: int, signed: bool) -> str:
    """Fixed decimals with a sign; a value that rounds to zero prints unsigned, so "-0.000" never appears."""
    text = f"{abs(x):.{digits}f}"
    if float(text) == 0:
        return text
    return f"{'-' if x < 0 else '+' if signed else ''}{text}"


def pct(x: float | None, digits: int = 1, signed: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{_signed(x * 100, digits, signed)}%"


def num(x: float | None, digits: int = 3, signed: bool = True) -> str:
    if x is None:
        return "n/a"
    return _signed(x, digits, signed)


#: Below this many dates a t statistic says nothing, and the report prints none.
MIN_DATES_FOR_T = 5


def t_of(row: dict[str, Any], digits: int = 2) -> str:
    return num(row["t"], digits) if row.get("dates", 0) >= MIN_DATES_FOR_T else "n/a"


def signs(values: list[int]) -> str:
    return " ".join("+" if s > 0 else "-" if s < 0 else "0" for s in values)


def years(window: dict[str, str]) -> str:
    return f"{window['from'][:4]}-{window['to'][:4]}"


def tick(value: bool | None) -> str:
    return "not evaluated" if value is None else ("yes" if value else "no")


def render_report(evidence: dict[str, Any], long_term: dict[str, Any]) -> str:
    lines: list[str] = []
    push = lines.extend
    design = evidence["design"]
    windows = design["windows"]
    test = design["test"]
    primary = evidence["primary"]
    rows = evidence["results"]
    row_of = {(row["model"], row["days"]): row for row in rows}
    p_row = row_of[(primary["model"], primary["days"])]
    baseline = row_of[(test["baseline"], primary["days"])]
    versus = primary["versusBaseline"]
    verdict = primary["verdict"]
    conditions = primary["conditions"]
    unblinded = evidence["holdoutUnblinded"]
    changes = evidence["config"]["changes"]
    # Changes made once the holdout had been evaluated: its numbers after them are not a first look.
    reopened = [change for change in changes if change["holdoutSeen"]]
    # Said wherever a model's holdout result is printed, once something was changed after the holdout had been seen.
    second_look = " These holdout figures were computed again after what was changed once the window had been seen (in the list under the verdict), so they are not a first look." if reopened else ""
    integrity = evidence["data"]["integrity"]
    # Symbols whose closes are scaled by something the split list does not hold (see check_integrity).
    off_grid = integrity.get("offGridSymbols") or []
    if off_grid:
        lowest = min(item["lowest"] for item in off_grid)
        off_grid_note = (
            f"Yahoo also scales some histories for an event it lists no split for (a spin-off, as a rule): the closes of {len(off_grid)} {'stock' if len(off_grid) == 1 else 'stocks'} "
            f"({', '.join(item['symbol'] for item in off_grid[:6])}{f' and {len(off_grid) - 6} more' if len(off_grid) > 6 else ''}) are off the cent grid for a stretch, where the close the floor reads is off by that event's factor. "
            f"The lowest such close is {lowest:.2f} dollars, "
            + ("far above the floor, so no decision turns on it. " if lowest >= 2 * design["minPrice"] else "too near the floor to rule out a wrong decision. ")
        )
    else:
        off_grid_note = ""
    power = {row["days"]: row for row in evidence["power"]}
    mde = power[primary["days"]]["minimumDetectableIc"]
    basket = evidence["basket"]["main"]
    ml_basket = basket["lgbm"]
    base_basket = basket["composite"]
    members = design["stocksPerDate"]["members"]
    main_gap = evidence["hindsight"][0]
    checks = evidence["checks"]
    risk = long_term["risk"]
    quintiles = risk["quintiles"]
    model = evidence["model"]
    label = f"{MODEL_LABEL[primary['model']]} at {primary['days']} sessions"

    adopted = primary["adopted"]
    blocked = primary["blockedBy"] == "survivor_universe"
    diagnostics = evidence["diagnostics"]
    by_universe = diagnostics["universes"]
    if adopted:
        verdict_en = "The ranking met the rule fixed in advance on a point-in-time universe and is adopted."
        verdict_zh = "达到了事先定好的规则，且股票池是时点数据，排名被采用"
    elif blocked:
        verdict_en = (
            "The ranking met the statistical rule fixed in advance, and it is not adopted: the universe holds only today's index members, "
            "and the evidence below says that alone can produce an edge like this one."
        )
        verdict_zh = "统计上达到了事先定好的规则，但不采用：股票池里只有今天还在指数里的公司，下面的证据表明，光是这一点就足以制造出这样的“优势”"
    elif verdict == "inverse":
        verdict_en = "The ranking failed the rule fixed in advance: out of sample, higher scores were followed by lower returns."
        verdict_zh = "没有达到事先定好的规则：样本外高分股票之后的收益反而更低"
    else:
        verdict_en = "The ranking did not meet the rule fixed in advance" + (": its out-of-sample edge cannot be told from zero." if not primary["conditions"]["significant"] else ": at least one condition failed.")
        verdict_zh = "没有达到事先定好的规则" + ("：样本外的优势和 0 分不开" if not primary["conditions"]["significant"] else "：至少有一项条件不成立")
    holdout = p_row.get("holdout")

    push(
        [
            f"# ML ranking model ({model['name']} v{model['version']})",
            "",
            "Generated by `python -m mlrank.run research --unblind` (research/mlrank) from the settings pinned in research/config.json "
            f"(config {evidence['config']['hash']}) and the bars cached by `npm run ml:bars` (data {evidence['data']['hash']}). "
            "lib/ml-research.json and lib/long-term.json hold the same numbers for the app. If this document and the code disagree, the code wins and this file is the bug.",
            "",
            "## 中文摘要",
            "",
            f"- **结论：{verdict_zh}。** 主检验（{MODEL_LABEL[primary['model']]}，{primary['days']} 个交易日，{windows['main']['from']} 至 {windows['main']['to']} 样本外，"
            f"{p_row['dates']} 个互不重叠的信号日）：平均秩 IC {num(p_row['ic'])}，t 值 {num(p_row['t'], 2)}，p 值 {num(p_row['p'], 3, False)}；"
            f"三个子区间的符号为 {signs(p_row['signs'])}。",
            f"- **和不拟合的基线比。** 五个经典因子按文献方向等权组合，在同样的日期上 IC 为 {num(baseline['ic'])}；模型减基线为 {num(versus['difference'])}（t 值 {num(versus['t'], 2)}）。"
            + ("模型的 IC 不低于基线，但两者之差本身在统计上并不显著。" if (versus["difference"] or 0) >= 0 and abs(versus["t"] or 0) < 2 else ("模型显著好于基线。" if (versus["difference"] or 0) > 0 else "模型没有比不训练的组合排得更好。")),
            f"- **后见之明越多，IC 越大。** 同一套流程换到“只要今天在指数里、当时已上市就算”的股票池（多出来的只是后来才被纳入指数的股票），IC 从 {num(by_universe['members']['ic'])} 升到 {num(by_universe['listed']['ic'])}"
            f"（t 值 {num(by_universe['listed']['t'], 2)}）。主股票池同样缺少后来被剔除和退市的公司，所以它的结果也可能来自同一个机制：跌得深、波动大的股票里，数据只留下了挺过来的那些，没挺过来的不在数据里。",
            f"- **这套设计能看见多大的信号。** {primary['days']} 日上能以 80% 把握检测到的最小 IC 是 {num(mde, 3, False)}，"
            + (
                "已经接近大盘股价量因子常见的 0.01–0.03。"
                if not (mde and mde > 0.03)
                else (
                    f"高于大盘股价量因子常见的 0.01–0.03：只有比常见水平更大的信号才可能显著，而这里测到的 {num(p_row['ic'])} 正是这样一个偏大的值，这本身就值得怀疑。"
                    if primary["conditions"]["significant"]
                    else "高于大盘股价量因子常见的 0.01–0.03，所以“没达到”的准确含义是“无法判断”，不是“已被否定”。"
                )
            ),
            f"- **分散的篮子。** 每 {primary['days']} 个交易日取模型分数最高的 {ml_basket['size']} 只（每个行业最多 {ml_basket['maxPerSector']} 只），扣除单边 {ml_basket['costBpsPerSide']:.0f} 个基点成本后年化 {pct(ml_basket['basket']['annualReturn'])}，"
            f"同一股票池等权为 {pct(ml_basket['universe']['annualReturn'])}；年化超额 {pct(ml_basket['excess']['annual'], 1, True)}"
            f"（95% 区间 {pct(ml_basket['excess']['annualInterval'][0], 1, True)} 至 {pct(ml_basket['excess']['annualInterval'][1], 1, True)}）。",
            f"- **后见之明。** 股票池是今天的标普 500 成分股，本身就是事后挑出来的：等权持有（按当时是否已在指数内）在主区间年化 {pct(main_gap['members'])}，"
            f"同期 RSP 为 {pct(main_gap['equalWeight'])}，SPY 为 {pct(main_gap['market'])}。",
        ]
    )
    if unblinded and holdout:
        lines.append(
            f"- **留出样本（{windows['holdout']['from']} 之后，"
            + (f"已不是第一次看：首次评估之后，因 Verdict 一节列出的 {len(reopened)} 处改动重新计算过" if reopened else "只看了一次")
            + f"）。** {holdout['dates']} 个信号日，IC {num(holdout['ic'])}，t 值 {num(holdout['t'], 2)}。"
        )
    push(
        [
            f"- **风险可以预测。** 过去一年的波动率与未来一年实际波动率的截面秩相关平均为 {num(risk['persistence']['mean'], 2, False)}"
            f"（{risk['persistence']['dates']} 个互不重叠的日期，最低 {num(risk['persistence']['min'], 2, False)}）。"
            f"波动最低的五分之一股票，一年内从高点回撤 {abs(risk['deepDrawdown']) * 100:.0f}% 以上的频率是 {pct(quintiles[0]['deepDrawdownShare'], 0)}，最高的五分之一是 {pct(quintiles[4]['deepDrawdownShare'], 0)}。",
            "- **本模型仅供研究和学习，不构成投资建议。** " + ("排名在应用里作为带证据的参考项显示。" if adopted else "排名不在应用里显示；应用只展示这里的检验结果和风险画像。要让排名被采用，需要先在包含已剔除、已退市成分股的股票池上重新通过同一条规则。"),
            "",
            "## Verdict",
            "",
            f"{verdict_en} The primary test, {label} on the {design['universe']['primary']} universe, gave a mean rank IC of {num(p_row['ic'])} over {p_row['dates']} non-overlapping signal dates "
            f"({windows['main']['from']} to {windows['main']['to']}): t {num(p_row['t'], 2)}, two-sided p {num(p_row['p'], 3, False)}.",
            "",
            "| Condition of the rule | Holds |",
            "|---|---|",
            f"| Mean IC positive with p below {primary['alpha']} | {tick(conditions['significant'])} |",
            f"| Same sign in every subperiod ({', '.join(years(w) for w in windows['subperiods'])}) | {tick(conditions['sameSignEverySubperiod'])} ({signs(p_row['signs'])}) |",
            f"| Not below the no-fit composite on the same dates | {tick(conditions['notBelowComposite'])} (difference {num(versus['difference'])}, t {num(versus['t'], 2)}) |",
            f"| Positive again in the holdout window | {tick(conditions['holdoutPositive'])}" + (f" (IC {num(holdout['ic'])} over {holdout['dates']} dates)" if unblinded and holdout else "") + " |",
            f"| For adoption: the universe is point-in-time | {tick(primary['pointInTimeUniverse'])} |",
            "",
            f"> {primary['rule']}",
            "",
            *(
                [
                    "The settings were pinned before any model result was computed. What changed after that, oldest first (research/config.json):",
                    "",
                    *(f"- **{change['date']}. {change['stage']}** {change['change']} Reason: {change['reason']}" for change in changes),
                    "",
                ]
                if changes
                else []
            ),
            "## Design",
            "",
            "Pinned in research/config.json before any model result was computed" + (f", except for what the {len(changes)} {'entry' if len(changes) == 1 else 'entries'} above changed." if changes else "."),
            "",
            f"- **Universe.** The {evidence['data']['universe']['count']} constituents of the S&P 500 on {str(evidence['data']['universe']['retrievedAt'])[:10]} "
            f"({evidence['data']['universe']['source']}), minus the second share class of three companies ({', '.join(evidence['data']['universe']['excluded'])}). "
            f"A stock enters a date's cross-section once it has joined the index (\"{design['universe']['primary']}\"), has 253 sessions of history and closed at {design['minPrice']} dollar or more, at the price it traded at on that day: "
            f"{members['min']} to {members['max']} stocks per date, median {members['median']}. The \"{design['universe']['robustness']}\" universe drops the membership condition as a robustness check.",
            f"- **Data.** Yahoo daily charts from {evidence['data']['from']} to {evidence['data']['to']}, dividend and split adjusted: {evidence['data']['stocks']} stocks, {evidence['data']['sessions']} sessions. "
            f"Each file also holds the split events of its symbol ({integrity['splitEvents']} in all, for {integrity['symbolsWithSplits']} stocks): the price floor multiplies the split-adjusted close back by the listed splits that came later, "
            "because a price divided by a split that had not happened yet is not a price anyone saw. " + off_grid_note +
            f"Every file names its own symbol, the download checked each symbol against Yahoo's answer and against a live quote, and the run checks for one ticker's prices under another name, stale files, gaps and near-duplicate series.",
            f"- **Signal dates.** Every {design['grid']['step']} sessions from {design['grid']['start']} ({design['gridDates']} dates). Features use bars up to the signal session's close.",
            f"- **Features.** {len(model['features'])} pure numbers per stock (returns, ratios, correlations; listed at the end), ranked within each date to (-0.5, 0.5).",
            "- **Label.** The return from the adjusted open of the next session to the adjusted close h sessions later, minus the same-day equal-weight mean of the cross-section, ranked within the date. "
            f"Horizons h: {', '.join(str(h) for h in design['horizons'])} sessions.",
            "- **Models.** (1) Composite: the equal-weight mean of five style factors' z-scores (12-1 momentum, 1-month reversal, 52-week high, low volatility, low beta), no fitting. "
            f"(2) Ridge regression, penalty chosen from {model['settings']['ridge']['alphas']}. "
            f"(3) LightGBM with {model['settings']['lgbm']['params']['num_leaves']} leaves, at least {model['settings']['lgbm']['params']['min_data_in_leaf']} rows per leaf, "
            f"learning rate {model['settings']['lgbm']['params']['learning_rate']}, the number of trees chosen from {model['settings']['lgbm']['rounds']}, averaged over {len(model['settings']['lgbm']['seeds'])} seeds.",
            f"- **Walk-forward.** Refit every {design['walkForward']['refitEvery']} signal dates on all earlier dates whose label window has closed (purged), at least {design['walkForward']['minTrainDates']} of them. "
            f"The one hyperparameter of each model is chosen on the latest {design['walkForward']['innerValidationDates']} training dates, which a purged inner fit never saw; the dates being predicted take no part in any fit or choice.",
            f"- **Windows.** Out-of-sample predictions start {design['walkForward']['oosFrom']}. Main window: {windows['main']['from']} to {windows['main']['to']}, by signal date. "
            f"Holdout: {windows['holdout']['from']} to {windows['holdout']['to']}, "
            + (
                "not evaluated in this run."
                if not unblinded
                else "evaluated once after everything else was final."
                if not reopened
                else f"first evaluated after everything else was final, and computed again after {'a change' if len(reopened) == 1 else f'{len(reopened)} changes'} made once it had been seen (in the list under the verdict): these are not first-look numbers."
            ),
            f"- **Statistic.** Mean cross-sectional Spearman IC on non-overlapping signal dates, t-test across dates. The primary test is {label}; "
            f"the other {len(rows) - 1} model-horizon cells are adjusted together (Holm, Benjamini-Hochberg). Costs: {test['costBpsPerSide']} bps per side.",
            "",
            f"## Results, main window ({windows['main']['from']} to {windows['main']['to']})",
            "",
            "| Model | h | Dates | Mean IC | t | p | Holm p | Sign " + " / ".join(years(w) for w in windows["subperiods"]) + " | All dates IC (NW t) | t over grid phases | Q5 - Q1 | t | Top-quintile turnover | Top quintile after costs, per year |",
            "|---|---:|---:|---:|---:|---:|---:|:---:|---:|:---:|---:|---:|---:|---:|",
        ]
    )
    for row in rows:
        phase = f"{num(row['phaseT'][0], 2)} to {num(row['phaseT'][1], 2)}" if row["phaseT"] else "n/a"
        lines.append(
            f"| {MODEL_LABEL[row['model']]} | {row['days']} | {row['dates']} | {num(row['ic'])} | {num(row['t'], 2)} | {num(row['p'], 3, False)} | {num(row['holmP'], 2, False)} | {signs(row['signs'])} | "
            f"{num(row['allDates']['ic'])} ({num(row['allDates']['t'], 2)}) | {phase} | {pct(row['spread'], 2, True)} | {num(row['spreadT'], 2)} | {pct(row['turnover'], 0)} | {pct(row['netTopExcessAnnual'], 1, True)} |"
        )
    push(
        [
            "",
            f"The primary cell is {label}; its Holm p is its own p. \"All dates\" uses every signal date with a Newey-West t; \"grid phases\" is the range of t when the non-overlapping grid starts one or more signal dates later. "
            "Q5 - Q1 is the highest minus the lowest prediction quintile's mean excess return per holding period. The last column is the top quintile's mean excess return over the cross-section, "
            "net of costs on its turnover, annualized.",
            "",
            "### Fitted models against the no-fit composite",
            "",
            "Difference of the two models' ICs on the dates both have (a minus b), with its t-test.",
            "",
            "| a | b | h | Dates | Mean difference | t | p |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for c in evidence["comparisons"]:
        lines.append(f"| {MODEL_LABEL[c['a']]} | {MODEL_LABEL[c['b']]} | {c['days']} | {c['dates']} | {num(c['difference'])} | {num(c['t'], 2)} | {num(c['p'], 3, False)} |")

    listed = {row["model"]: row for row in evidence["listed"]}
    push(
        [
            "",
            "### Robustness",
            "",
            "Mean ICs on the same dates: ranks demeaned within sectors; forward returns net of trailing beta times SPY's return; without the top "
            f"{test['exWinnersShare'] * 100:.0f}% of stocks by ex-post annualized return over the window; and the whole study repeated on the \"{design['universe']['robustness']}\" universe at {primary['days']} sessions.",
            "",
            "| Model | h | IC | Sector-neutral | Beta-adjusted | Without winners | " + f"\"{design['universe']['robustness']}\" universe (t) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in rows:
        other = listed.get(row["model"]) if row["days"] == primary["days"] else None
        lines.append(
            f"| {MODEL_LABEL[row['model']]} | {row['days']} | {num(row['ic'])} | {num(row['sectorNeutralIc'])} | {num(row['betaAdjustedIc'])} | {num(row['exWinnersIc'])} | "
            + (f"{num(other['ic'])} ({num(other['t'], 2)})" if other else "")
            + " |"
        )

    tilt = {row["feature"]: row for row in diagnostics["tilt"]}
    def lean(feature: str, correlation: float) -> str:
        if feature == "maxdd_252":  # a negative number: a low value is a deep fall
            return "a deep fall over the last year" if correlation < 0 else "only shallow falls over the last year"
        if feature == "high52":
            return "a price far below its 52-week high" if correlation < 0 else "a price near its 52-week high"
        if feature == "rev_1m":
            return f"a {'low' if correlation < 0 else 'high'} return over the last month"
        return f"{'high' if correlation > 0 else 'low'} {CHARACTERISTIC_LABEL[feature]}"

    leans = [
        lean(row["feature"], row["correlation"])
        for row in sorted(diagnostics["tilt"], key=lambda r: -abs(r["correlation"] or 0))
        if row["correlation"] is not None and abs(row["correlation"]) >= 0.15
    ]
    side = {1: "high values", -1: "low values", 0: "no settled view"}
    push(
        [
            "",
            "## Survivorship: what an IC on this universe is worth",
            "",
            "The universe is today's index. A company that was removed after a long decline, went bankrupt or was bought is not in it, at any date. "
            "So of the stocks that had fallen hard by some past date, the data holds only the ones that pulled through: among survivors, \"buy what fell and what swings\" looks better than it was. "
            "A fitted model can learn that in the training years and be rewarded for it in the test years, because both are filtered the same way; no walk-forward split protects against it. "
            f"The diagnostics below describe {label} on the main window. They were added after the main-window results were seen and take no part in the rule.",
            "",
            f"- **More hindsight, larger IC.** On the \"{design['universe']['primary']}\" universe (a median of {by_universe['members']['stocksPerDate']} stocks per date) the IC is {num(by_universe['members']['ic'])} (t {num(by_universe['members']['t'], 2)}). "
            f"On \"{design['universe']['robustness']}\" ({by_universe['listed']['stocksPerDate']} stocks), which only adds stocks before they joined the index, it is {num(by_universe['listed']['ic'])} (t {num(by_universe['listed']['t'], 2)}).",
            f"- **The textbook directions point the wrong way here.** The no-fit composite, which sides with the literature on all five style factors, has an IC of {num(baseline['ic'])} at {primary['days']} sessions; "
            f"its basket trailed the universe by {pct(abs(base_basket['excess']['annual']), 1)} a year." if (baseline["ic"] or 0) < 0 and (base_basket["excess"]["annual"] or 0) < 0 else
            f"- **The no-fit composite** has an IC of {num(baseline['ic'])} at {primary['days']} sessions.",
            f"- **The basket's edge is larger than a price signal earns.** {pct(ml_basket['excess']['annual'], 1, True)} a year over its own universe after costs, with a tracking error of {pct(ml_basket['excess']['trackingError'], 1)}. "
            "Published large-cap price signals are worth a small fraction of that before costs.",
            ("- **What the score buys.** It is higher for stocks with " + ", ".join(leans) + "." if leans else "- **What the score buys.** No characteristic below correlates with the score at 0.15 or more."),
            *(
                [
                    "- **Nearer the date the list was taken, the filter is weakest.** A stock in the holdout only had to stay in the index for up to three years. "
                    f"The IC by subperiod of the main window is {', '.join(num(value) for value in p_row['subperiodIc'])}; in the holdout it is {num(holdout['ic'])} over {holdout['dates']} dates"
                    + "".join(
                        f", and {num(other['holdout']['ic'])} over {other['holdout']['dates']} dates at {other['days']} sessions"
                        for other in rows
                        if other["model"] == primary["model"] and other["days"] < primary["days"] and other.get("holdout")
                    )
                    + "."
                    + second_look
                ]
                if unblinded and holdout
                else []
            ),
            "",
            "| Characteristic | Rank correlation with the score | The literature expects to do better | IC of the characteristic here | t |",
            "|---|---:|:---:|---:|---:|",
        ]
    )
    for row in diagnostics["featureIc"]:
        lines.append(f"| {CHARACTERISTIC_LABEL[row['feature']]} (`{row['feature']}`) | {num(tilt[row['feature']]['correlation'], 2)} | {side[row['expected']]} | {num(row['ic'])} | {num(row['t'], 2)} |")
    push(
        [
            "",
            "A characteristic's IC is positive when stocks with high values did better. Deepest fall is a negative number, so a low value is a deep fall.",
            "",
            f"The score's IC by size (thirds of each date's cross-section by {CHARACTERISTIC_LABEL['dollar_volume_63']}). A large member rarely leaves the index over one bad stretch, so the survivor filter bites least in the largest third:",
            "",
            "| Third | Stocks per date | IC of the score | t |",
            "|---|---:|---:|---:|",
        ]
    )
    for row in diagnostics["sizeTerciles"]:
        name = {1: "Smallest", 2: "Middle", 3: "Largest"}[row["tercile"]]
        lines.append(f"| {name} | {row['stocks']} | {num(row['ic'])} | {num(row['t'], 2)} |")
    push(
        [
            "",
            "This does not prove the edge is an artifact. It shows that this universe cannot tell an artifact from an edge, which is why a pass here is recorded and not adopted. "
            "The test that can tell needs the constituents that left the index, including the delisted ones, which Yahoo does not serve.",
        ]
    )

    push(["", "## Holdout", ""])
    if unblinded:
        push(
            [
                f"Signal dates from {windows['holdout']['from']} on, "
                + ("evaluated once." if not reopened else "first evaluated when everything else was final and computed again after what was changed once it had been seen (in the list under the verdict), so not a first look.")
                + " With this few dates the window can confirm a sign, not measure an edge.",
                "",
                "| Model | h | Dates | Mean IC | t | All dates IC (NW t) | Q5 - Q1 |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in rows:
            h = row["holdout"]
            lines.append(f"| {MODEL_LABEL[row['model']]} | {row['days']} | {h['dates']} | {num(h['ic'])} | {t_of(h)} | {num(h['allDates']['ic'])} ({num(h['allDates']['t'], 2)}) | {pct(h['spread'], 2, True)} |")
        push(["", f"No t is printed below {MIN_DATES_FOR_T} dates. \"All dates\" uses every signal date in the window, which overlap at the longer horizons."])
    else:
        lines.append("Not evaluated in this run.")

    push(
        [
            "",
            "## Power",
            "",
            "Smallest true mean IC a two-sided 5% test detects with 80% power, from the median standard deviation of the three models' per-date ICs. "
            "The last column is the standard deviation a per-date IC would have from sampling alone (about 1 / sqrt(n - 1) for n stocks): what exceeds it is the IC moving over time.",
            "",
            "| h | Dates | IC standard deviation | Minimum detectable IC | Sampling noise alone |",
            "|---:|---:|---:|---:|---:|",
        ]
    )
    for row in evidence["power"]:
        lines.append(f"| {row['days']} | {row['dates']} | {num(row['sdIc'], 3, False)} | {num(row['minimumDetectableIc'], 3, False)} | {num(row['samplingNoise'], 3, False)} |")
    lines.append("")
    lines.append(
        "Published large-cap price factors have monthly ICs of about 0.01 to 0.03. "
        + ("Every horizon's detectable IC is above that range: a null here means \"cannot tell\", not \"disproven\"." if all((row["minimumDetectableIc"] or 1) > 0.03 for row in evidence["power"]) else "Where the detectable IC is above that range, a null means \"cannot tell\", not \"disproven\".")
    )

    def basket_rows(study: dict[str, Any], name: str) -> list[str]:
        return [
            f"| {name} | {pct(study['basket']['annualReturn'])} | {pct(study['basket']['volatility'])} | {pct(study['basket']['maxDrawdown'])} | {pct(study['excess']['annual'], 1, True)} "
            f"({pct(study['excess']['annualInterval'][0], 1, True)} to {pct(study['excess']['annualInterval'][1], 1, True)}) | {num(study['excess']['t'], 2)} | {pct(study['excess']['beatShare'], 0)} | {pct(study['turnover'], 0)} | {pct(study['excess']['trackingError'])} |",
        ]

    def fund_rows(study: dict[str, Any]) -> list[str]:
        return [
            f"| Universe, equal weights | {pct(study['universe']['annualReturn'])} | {pct(study['universe']['volatility'])} | {pct(study['universe']['maxDrawdown'])} | | | | | |",
            f"| RSP (equal-weight S&P 500) | {pct(study['equalWeightFund']['annualReturn'])} | {pct(study['equalWeightFund']['volatility'])} | {pct(study['equalWeightFund']['maxDrawdown'])} | | | | | |",
            f"| SPY | {pct(study['marketFund']['annualReturn'])} | {pct(study['marketFund']['volatility'])} | {pct(study['marketFund']['maxDrawdown'])} | | | | | |",
        ]

    header = [
        "| Portfolio | Return per year | Volatility | Deepest drawdown | Excess over the universe per year (95% interval) | t | Periods ahead | Names replaced per rebalance | Tracking error |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    push(
        [
            "",
            "## A diversified basket",
            "",
            f"The {ml_basket['size']} highest scores, at most {ml_basket['maxPerSector']} per sector, equal weights, rebalanced every {ml_basket['rebalanceSessions']} sessions at the next open, "
            f"{ml_basket['costBpsPerSide']:.0f} bps per side on what changes hands, marked to market daily. The comparison is the same cross-section in equal weights on the same dates, without costs. "
            f"Main window: {ml_basket['periods']} holding periods, {ml_basket['from']} to {ml_basket['to']}; the interval is a moving-block bootstrap over periods.",
            "",
            *header,
            *basket_rows(ml_basket, f"{MODEL_LABEL['lgbm']} basket"),
            *basket_rows(base_basket, f"{MODEL_LABEL['composite']} basket"),
            *fund_rows(ml_basket),
        ]
    )
    if unblinded and evidence["basket"]["holdout"]:
        hold = evidence["basket"]["holdout"]
        push(
            [
                "",
                f"Holdout window: {hold['lgbm']['periods']} holding periods, {hold['lgbm']['from']} to {hold['lgbm']['to']}." + second_look,
                "",
                *header,
                *basket_rows(hold["lgbm"], f"{MODEL_LABEL['lgbm']} basket"),
                *basket_rows(hold["composite"], f"{MODEL_LABEL['composite']} basket"),
                *fund_rows(hold["lgbm"]),
            ]
        )
    push(
        [
            "",
            "The universe's lead over RSP and SPY is hindsight (next section), not skill; only the excess over the universe says anything about the ranking.",
            "",
            "## Hindsight in the universe",
            "",
            "Annualized returns on SPY's sessions: the cross-section in equal weights rebalanced daily, RSP and SPY.",
            "",
            f"| Period | \"{design['universe']['primary']}\" | \"{design['universe']['robustness']}\" | RSP | SPY | Gap vs RSP | Gap vs SPY |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in evidence["hindsight"]:
        gap = lambda other: pct(row["members"] - other, 1, True) if row["members"] is not None and other is not None else "n/a"  # noqa: E731
        lines.append(f"| {row['from']} to {row['to']} | {pct(row['members'])} | {pct(row['listed'])} | {pct(row['equalWeight'])} | {pct(row['market'])} | {gap(row['equalWeight'])} | {gap(row['market'])} |")
    push(
        [
            "",
            "The list is today's index: companies that were removed, went bankrupt or were bought are missing, and the ones that stayed did well enough to stay. "
            "That flatters every absolute return on this universe and can favour both momentum (future members rose into the index) and reversal (the losers still listed are the ones that pulled through).",
            "",
            "## Checks on the harness",
            "",
            f"- **Shuffled labels.** {MODEL_LABEL[checks['model']]} at {checks['days']} sessions, trained on labels permuted within each date: out-of-sample IC against those labels {num(checks['shuffledLabels']['ic'])} "
            f"(t {num(checks['shuffledLabels']['t'], 2)}, {checks['shuffledLabels']['dates']} dates). "
            + ("Nothing leaks from a label into the fit that predicts it." if abs(checks["shuffledLabels"]["t"] or 0) < 2 else "This should be zero and is not: treat every result here as suspect.")
            + f" (Against the true labels the same predictions have an IC of {num(checks['shuffledLabels']['icAgainstTrueLabels'])}.)",
            f"- **Planted leak.** With a noisy copy of the label (rank correlation about {num(checks['plantedLeak']['labelCorrelation'], 2, False)}) added as a feature, the out-of-sample IC is {num(checks['plantedLeak']['ic'])} "
            f"(t {num(checks['plantedLeak']['t'], 1)}): the harness sees a signal when one exists.",
            (
                f"- **Parity with the app.** The same code and data reproduce {checks['parity']['rows']} published ICs of lib/factor-research.json (the app's TypeScript study on its 78 stocks) "
                f"to within {num(checks['parity']['largestDifference'], 4, False)}" + ("." if checks["parity"]["ok"] else ", which is outside the tolerance: investigate before trusting either.")
                if checks["parity"]["rows"]
                else "- **Parity with the app.** Not run: the app's factor study was not available."
            ),
            "- **No look-ahead in features and labels**, purging, reproducible fits and the statistics themselves are covered by `python -m pytest` in research/.",
        ]
    )

    if evidence["importance"]:
        push(
            [
                "",
                "## What the model leans on",
                "",
                f"Share of the split gain in the live {MODEL_LABEL['lgbm']} model at {primary['days']} sessions (trained on every closed label up to {evidence['live']['asOf']}). "
                "It describes the fitted trees, not what predicts returns.",
                "",
                "| Feature | Gain share | Definition |",
                "|---|---:|---|",
            ]
        )
        described = {f["name"]: f["description"] for f in model["features"]}
        for item in evidence["importance"][:10]:
            lines.append(f"| {item['name']} | {pct(item['share'], 1)} | {described[item['name']]} |")

    push(
        [
            "",
            "## Risk over a year: what the data does forecast",
            "",
            f"On every signal date from {risk['from']} to {risk['to']} the cross-section is cut into quintiles of trailing 252-session volatility (Q1 calmest) and followed for {risk['horizon']} sessions. "
            f"Trailing volatility ranked the next year's realized volatility with a mean rank correlation of {num(risk['persistence']['mean'], 2, False)} over {risk['persistence']['dates']} non-overlapping dates "
            f"(never below {num(risk['persistence']['min'], 2, False)}, t {num(risk['persistence']['t'], 1, False)}). The windows of neighbouring dates overlap, so the shares below describe frequencies.",
            "",
            f"| Quintile | Stock-years | Median trailing volatility | Fell {abs(risk['deepDrawdown']) * 100:.0f}% or more from a peak | Lost {abs(risk['loss']) * 100:.0f}% or more | Median deepest fall | Median return | Median realized volatility |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for q in quintiles:
        lines.append(
            f"| Q{q['quintile']} | {q['observations']} | {pct(q['medianVolatility'], 0)} | {pct(q['deepDrawdownShare'])} | {pct(q['lossShare'])} | {pct(q['medianDrawdown'], 0)} | {pct(q['medianReturn'], 1, True)} | {pct(q['medianRealizedVolatility'], 0)} |"
        )
    lines.append("")
    lines.append(f"Share that fell {abs(risk['deepDrawdown']) * 100:.0f}% or more, Q1 to Q5, by subperiod:")
    lines.append("")
    for sub in risk["subperiods"]:
        lines.append(f"- {sub['from'][:4]} to {sub['to'][:4]}: " + " / ".join(pct(share) for share in sub["deepDrawdownShare"]))
    push(
        [
            "",
            "The median return column is a description of this survivor universe, not a forecast: low and high volatility stocks are not told apart on return by any test above.",
            "",
            "## Index funds over every holding period",
            "",
            "Every window that starts on a 21-session grid, from dividend-adjusted closes. Windows overlap heavily, so this is the history each fund has had, not a sample of independent outcomes and not a forecast.",
            "",
            "| Fund | Held for | Windows | Ended higher | Worst | 5% | Median | 95% | Best | Median deepest fall | Worst fall |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for fund in long_term["funds"]:
        for window in fund["windows"]:
            a = window["annualReturn"]
            lines.append(
                f"| {fund['symbol']} (from {fund['from'][:4]}) | {window['years']} y | {window['windows']} | {pct(window['positiveShare'], 0)} | {pct(a['worst'], 1, True)} | {pct(a['p05'], 1, True)} | {pct(a['median'], 1, True)} | {pct(a['p95'], 1, True)} | {pct(a['best'], 1, True)} | "
                f"{pct(window['drawdown']['median'], 0)} | {pct(window['drawdown']['worst'], 0)} |"
            )
    lines.append("")
    lines.append("Returns are annualized. Deepest falls of the whole history:")
    lines.append("")
    for fund in long_term["funds"]:
        d = fund["deepestDrawdown"]
        back = f"back at the peak on {d['recovered']} ({d['sessionsToRecover']} sessions after it)" if d["recovered"] else "not yet back at the peak"
        lines.append(f"- {fund['symbol']}: {pct(d['depth'], 0)} from {d['peak']} to {d['trough']}, {back}; {pct(fund['annualReturn'])} a year over {fund['years']:.1f} years.")

    push(
        [
            "",
            "## Limitations",
            "",
            "- **Survivorship.** Today's index members only. Delisted and removed companies are missing; the membership date removes the look-ahead of \"it will be added later\" but not the missing losers. A point-in-time universe needs data Yahoo does not have.",
            "- **Power.** Few independent dates at long horizons: the 126- and 252-session rows are descriptive. A longer horizon cannot be validated with this much history, by any model.",
            "- **Prices only.** No fundamentals: they have no point-in-time history here, and today's fundamentals pasted on past dates would be look-ahead.",
            "- **One market, one era.** US large caps, 2000 to 2026, mostly a bull market with three sharp sell-offs.",
            "- **Costs.** A flat cost per side, fills at the open, no market impact, no taxes.",
            "- **Data.** Yahoo charts can be revised, and adjusted closes are recomputed on every download; the data hash identifies the exact bars behind every number.",
            "- **Holdout.** "
            + (
                ("Not evaluated in this run; it had been evaluated before (see the changes listed under the verdict)." if reopened else "Not evaluated in this run.")
                if not unblinded
                else "It has now been seen"
                + (f", and computed again after {'a change' if len(reopened) == 1 else f'{len(reopened)} changes'} made since (listed under the verdict)" if reopened else "")
                + ". Any later change to features, labels or models makes it a window the model was tuned on; a new holdout must then be set aside and waited for."
            ),
            "",
            "## Features",
            "",
            "| Feature | Definition |",
            "|---|---|",
        ]
    )
    for f in model["features"]:
        lines.append(f"| {f['name']} | {f['description']} |")
    push(
        [
            "",
            "## Reproduce",
            "",
            "```",
            "npm run ml:universe          # the constituent list (research/universe/sp500.json)",
            "npm run ml:bars              # daily bars into ~/.cache/investseek/research-bars, with identity checks",
            "cd research",
            "python -m venv .venv && .venv/bin/pip install -r requirements.txt   # Windows: .venv\\Scripts\\pip",
            "python -m pytest             # the package's own tests",
            "python -m mlrank.run check   # integrity of the bars, parity with the app's factor study",
            "python -m mlrank.run research --unblind",
            "```",
            "",
            "A new download changes the data hash and, slightly, every number. Changing research/config.json changes the config hash; record why under `changes`.",
            "",
            "## Disclaimer",
            "",
            "This is research for education. It is not investment advice and not a recommendation to buy or sell any security. Past results do not predict future returns.",
            "",
            "本模型仅用于学习与研究，不构成任何投资建议或买卖推荐。历史表现不代表未来收益。",
            "",
        ]
    )
    return "\n".join(lines)
