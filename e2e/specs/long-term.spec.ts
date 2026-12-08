import { formatCorrelation, formatIc, pct } from "@/components/lab/stats-format";
import { ALLOC_SLEEVES, ALLOC_SYMBOLS, currentTarget, PAPER_START, paperRecord } from "@/lib/alloc-model";
import { formatDate, formatInteger, tpl } from "@/lib/format";
import { MESSAGES } from "@/lib/i18n/messages";
import longTermJson from "@/lib/long-term.json";
import { mlResult, mlStatus, type LongTermData, type MlResearch } from "@/lib/ml-research";
import mlResearchJson from "@/lib/ml-research.json";

import { fetchHistory } from "../support/personal";
import { panel } from "../support/research";
import { expect, test } from "../support/test";

// The long-term page (/long-term) and the factor lab's ML panel against the committed files they are drawn from
// (lib/long-term.json, lib/ml-research.json). Every expected figure is computed from those files here. The basket's
// risk figures come from price history and are covered by components/long-term/basket.test.ts; here the basket is
// checked for what it holds, what it writes to the address bar and what it reads back from it.

const DATA = longTermJson as unknown as LongTermData;
const RESEARCH = mlResearchJson as unknown as MlResearch;
const L = MESSAGES.en.longterm;
const LAB = MESSAGES.en.lab.ml;
const STATUS = mlStatus({ verdict: DATA.ranking.verdict, adopted: DATA.ranking.shown });

test.describe("long-term holding", () => {
  test("the findings state the committed numbers and the ranking's status", async ({ page, app }) => {
    await app.goto("/long-term");
    const findings = page.getByRole("region", { name: L.title, exact: true });
    const fund = DATA.funds[0];
    const decade = fund.windows.find((row) => row.years === 10)!;
    await expect(findings).toContainText(
      tpl(L.findings.index.body, {
        windows: formatInteger(decade.windows, "en"),
        years: 10,
        from: fund.from.slice(0, 4),
        share: pct(decade.positiveShare, 0),
        median: pct(decade.annualReturn.median, 1, true),
        worst: pct(decade.annualReturn.worst, 1, true),
      }),
    );
    const risk = DATA.risk;
    await expect(findings).toContainText(tpl(L.findings.persistence.body, { mean: formatCorrelation(risk.persistence.mean), min: formatCorrelation(risk.persistence.min), dates: risk.persistence.dates }));
    await expect(findings).toContainText(tpl(L.findings.drawdown.value, { calm: pct(risk.quintiles[0].deepDrawdownShare, 0), wild: pct(risk.quintiles[4].deepDrawdownShare, 0) }));
    // The ranking: its status in words, and a way to the evidence. No percentile column unless it was adopted.
    await expect(findings).toContainText(LAB.status[STATUS]);
    await expect(findings).toContainText(L.findings.ranking.body[STATUS]);
    await expect(findings.getByRole("link", { name: L.findings.ranking.link })).toHaveAttribute("href", "/lab#ml");
    const table = panel(page, L.candidates.title).getByRole("table");
    await expect(table.getByRole("columnheader", { name: L.candidates.cols.percentile })).toHaveCount(DATA.ranking.shown ? 1 : 0);
  });

  test("the allocation experiment shows this month's weights and its paper record from the ETF prices", async ({ page, app, request }) => {
    await app.goto("/long-term");
    const alloc = page.getByRole("region", { name: L.alloc.title });
    await expect(alloc).toContainText(tpl(L.alloc.evidence, { pin: formatDate(PAPER_START, "en", "UTC") }));

    const history = await fetchHistory(request, ALLOC_SYMBOLS, "5y");
    const target = currentTarget(history.dates, history.closes);
    expect(target).not.toBeNull();
    await expect(alloc).toContainText(tpl(L.alloc.month, { date: formatDate(target!.date, "en", "UTC") }));
    const table = alloc.getByRole("table", { name: L.alloc.monthCaption });
    await expect(table.getByRole("row")).toHaveCount(ALLOC_SLEEVES.length + 2);
    for (const sleeve of ALLOC_SLEEVES) {
      const row = table.getByRole("row").filter({ hasText: L.alloc.names[sleeve.key] });
      await expect(row.getByRole("cell").nth(3)).toHaveText(pct(target!.weights[sleeve.symbol] ?? 0, 1));
    }
    await expect(table.getByRole("row").filter({ hasText: L.alloc.cash }).getByRole("cell").nth(3)).toHaveText(pct(target!.cash, 1));

    // At the suite's default clock the rules are not frozen yet, so the panel says when the record starts; with
    // E2E_NOW moved past the first month end after the pin date, it shows the record computed from the same prices.
    const record = paperRecord(history.dates, history.closes);
    if (record.start === null || record.points.length < 2) {
      await expect(alloc).toContainText(tpl(L.alloc.noRecord, { pin: formatDate(PAPER_START, "en", "UTC") }));
    } else {
      await expect(alloc).toContainText(tpl(L.alloc.record, { date: formatDate(record.start, "en", "UTC") }));
      const totals = alloc.getByRole("table", { name: L.alloc.recordCaption });
      const last = record.points.at(-1)!;
      await expect(totals.getByRole("row").filter({ hasText: L.alloc.model }).getByRole("cell").nth(1)).toHaveText(pct(last.model - 1, 1, true));
      await expect(totals.getByRole("row").filter({ hasText: L.alloc.benchmark }).getByRole("cell").nth(1)).toHaveText(pct(last.benchmark - 1, 1, true));
    }
  });

  test("the fund table has a row per holding length for the fund picked", async ({ page, app }) => {
    await app.goto("/long-term");
    const funds = panel(page, L.funds.title);
    const rows = funds.getByRole("table").getByRole("row");
    for (const fund of DATA.funds) {
      await funds.getByRole("radio", { name: fund.symbol, exact: true }).click();
      await expect(rows).toHaveCount(fund.windows.length + 1);
      await expect(rows.nth(1)).toContainText(pct(fund.windows[0].positiveShare, 0));
      await expect(funds).toContainText(tpl(L.funds.deepest, { depth: pct(fund.deepestDrawdown.depth, 0), peak: fund.deepestDrawdown.peak, trough: fund.deepestDrawdown.trough }));
    }
  });

  test("the constituents filter by fifth, and a name goes into the basket and out again", async ({ page, app }) => {
    await app.goto("/long-term");
    const constituents = panel(page, L.candidates.title);
    const count = (fifth: number | null) => DATA.candidates.filter((row) => fifth === null || row.quintile === fifth).length;
    await expect(constituents).toContainText(tpl(L.candidates.count, { shown: count(1), total: count(null) }));
    await constituents.getByRole("radio", { name: tpl(L.risk.q, { q: 5 }), exact: true }).click();
    await expect(constituents).toContainText(tpl(L.candidates.count, { shown: count(5), total: count(null) }));
    await constituents.getByRole("radio", { name: tpl(L.risk.q, { q: 1 }), exact: true }).click();

    // The calmest constituent heads the table (sorted by volatility); its button puts it in the basket.
    const first = DATA.candidates[0].symbol;
    await expect(constituents.getByRole("table").getByRole("row").nth(1)).toContainText(first);
    const basket = panel(page, L.basket.title);
    await expect(basket).toContainText(L.basket.empty);
    await constituents.getByRole("button", { name: tpl(L.candidates.add, { symbol: first }), exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`[?]basket=${first}$`));
    await expect(basket.getByRole("link", { name: first, exact: true })).toBeVisible();
    await expect(constituents.getByRole("button", { name: tpl(L.candidates.remove, { symbol: first }), exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(basket).toContainText(tpl(L.basket.count, { n: 1, sectors: 1 }));

    await basket.getByRole("button", { name: tpl(L.basket.remove, { symbol: first }), exact: true }).click();
    await expect(basket).toContainText(L.basket.empty);
    await expect(page).not.toHaveURL(/basket=/);
  });

  test("a basket link reopens the basket without names the page does not know", async ({ page, app }) => {
    await app.goto("/long-term?basket=KO,ZZZZ,PG,KO");
    const basket = panel(page, L.basket.title);
    await expect(basket.getByRole("link", { name: "KO", exact: true })).toBeVisible();
    await expect(basket.getByRole("link", { name: "PG", exact: true })).toBeVisible();
    await expect(basket.getByRole("link")).toHaveCount(2);
    await expect(basket).toContainText(tpl(L.basket.count, { n: 2, sectors: 1 }));
    await expect(basket).toContainText(L.basket.disclaimer);
    await basket.getByRole("button", { name: L.basket.clear, exact: true }).click();
    await expect(basket.getByRole("button", { name: tpl(L.basket.starter, { n: 10, cap: 2 }), exact: true })).toBeVisible();
  });
});

test.describe("factor lab, ML ranking model", () => {
  test.skip(({ isMobile }) => isMobile, "The lab shows the same files on phones, in scrolling tables; one project is enough.");

  test("the panel states the verdict, every condition of the rule and the primary result", async ({ page, app }) => {
    await app.goto("/lab");
    const ml = panel(page, LAB.title);
    await expect(ml.getByText(LAB.status[mlStatus(RESEARCH.primary)], { exact: true })).toBeVisible();

    const table = ml.getByRole("table", { name: LAB.caption });
    await expect(table.getByRole("columnheader")).toHaveText([LAB.model, ...RESEARCH.design.horizons.map((days) => tpl(MESSAGES.en.lab.factors.horizon, { days }))]);
    await expect(table.getByRole("row")).toHaveCount(4);
    const primary = mlResult(RESEARCH, RESEARCH.primary.model, RESEARCH.primary.days)!;
    await expect(table.getByRole("row").filter({ hasText: LAB.names[RESEARCH.primary.model] })).toContainText(formatIc(primary.ic));

    const rule = ml.getByRole("table", { name: LAB.ruleCaption });
    const conditions = RESEARCH.primary.conditions;
    const holds = [conditions.significant, conditions.sameSignEverySubperiod, conditions.notBelowComposite, conditions.holdoutPositive, RESEARCH.primary.pointInTimeUniverse];
    await expect(rule.getByRole("row")).toHaveCount(holds.length + 1);
    for (const [index, value] of holds.entries()) {
      await expect(rule.getByRole("row").nth(index + 1).getByRole("cell").last()).toHaveText(value === null ? "—" : value ? LAB.yes : LAB.no);
    }
    // The heading and the note that says when each condition was set are on screen; lib/ml-research.test.ts holds
    // their wording to the change log.
    await expect(ml.getByRole("heading", { name: LAB.ruleTitle, exact: true })).toBeVisible();
    await expect(ml.getByText(LAB.ruleNote, { exact: true })).toBeVisible();
    // A pass on a universe of survivors is recorded, not adopted, and the panel says why.
    await expect(ml.getByRole("heading", { name: LAB.whyTitle })).toHaveCount(mlStatus(RESEARCH.primary) === "recorded" ? 1 : 0);
  });
});
