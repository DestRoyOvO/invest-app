import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";
import { z } from "zod";

import { MESSAGES } from "./i18n/messages";
import longTermJson from "./long-term.json";
import { fundWindow, ML_MODELS, mlResult, mlStatus, type LongTermData, type MlResearch } from "./ml-research";
import mlResearchJson from "./ml-research.json";
import { SECTOR_KEYS } from "./universe";

// lib/ml-research.json and lib/long-term.json are written by the Python research (research/). These tests hold the
// committed files to the shapes the app reads, to the settings pinned in research/config.json, and to each other, so
// a hand edit or a half-finished run cannot reach a page.

const research = mlResearchJson as unknown as MlResearch;
const longTerm = longTermJson as unknown as LongTermData;
const config = JSON.parse(readFileSync("research/config.json", "utf8")) as {
  changes: MlResearch["config"]["changes"];
  horizons: number[];
  universe: { pointInTime: boolean };
  windows: MlResearch["design"]["windows"];
  test: MlResearch["design"]["test"];
  data: { to: string; exclude: string[]; funds: string[]; minPrice: number };
  risk: { horizon: number; deepDrawdown: number; loss: number; drawdownSessions: number };
  core: { years: number[] };
};

const nullable = z.number().nullable();
const window = z.strictObject({ from: z.iso.date(), to: z.iso.date() });
const summary = {
  dates: z.number().int().nonnegative(),
  ic: nullable,
  sd: nullable,
  t: nullable,
  p: nullable,
  allDates: z.strictObject({ dates: z.number().int(), ic: nullable, t: nullable }),
  spread: nullable,
  spreadT: nullable,
  topExcess: nullable,
  turnover: nullable,
  netTopExcessAnnual: nullable,
  stocksPerDate: z.number().int().nullable(),
};
const model = z.enum(["composite", "ridge", "lgbm"]);
const sign = z.union([z.literal(1), z.literal(-1), z.literal(0)]);
const result = z.strictObject({
  model,
  days: z.number().int().positive(),
  ...summary,
  phaseT: z.tuple([z.number(), z.number()]).nullable(),
  subperiodIc: z.array(nullable),
  signs: z.array(sign),
  topExcessT: nullable,
  sectorNeutralIc: nullable,
  betaAdjustedIc: nullable,
  exWinnersIc: nullable,
  holmP: nullable,
  bhQ: nullable,
  chosen: z.record(z.string(), z.number().int().positive()).optional(),
  holdout: z.strictObject(summary).optional(),
});
const comparison = z.strictObject({ a: model, b: model, days: z.number().int(), dates: z.number().int(), difference: nullable, t: nullable, p: nullable });
const pathStats = z.strictObject({ annualReturn: nullable, volatility: nullable, maxDrawdown: z.number().max(0) });
const basket = z.strictObject({
  size: z.number().int(),
  maxPerSector: z.number().int(),
  rebalanceSessions: z.number().int(),
  costBpsPerSide: z.number(),
  from: z.iso.date(),
  to: z.iso.date(),
  periods: z.number().int().positive(),
  basket: pathStats,
  universe: pathStats,
  equalWeightFund: pathStats,
  marketFund: pathStats,
  turnover: nullable,
  sectorsHeld: z.number(),
  excess: z.strictObject({
    perPeriod: nullable,
    annual: nullable,
    t: nullable,
    p: nullable,
    annualInterval: z.tuple([z.number(), z.number()]).nullable(),
    beatShare: z.number().min(0).max(1),
    trackingError: z.number(),
    informationRatio: nullable,
  }),
});
const basketPair = z.strictObject({ lgbm: basket, composite: basket });
const gate = {
  verdict: z.enum(["pass", "inconclusive", "inverse"]),
  adopted: z.boolean(),
  blockedBy: z.literal("survivor_universe").nullable(),
  pointInTimeUniverse: z.boolean(),
  alpha: z.number(),
  conditions: z.strictObject({ significant: z.boolean(), sameSignEverySubperiod: z.boolean(), notBelowComposite: z.boolean(), holdoutPositive: z.boolean().nullable() }),
  rule: z.string().min(50),
};
const researchSchema = z.strictObject({
  model: z.strictObject({
    name: z.string(),
    version: z.string(),
    features: z.array(z.strictObject({ name: z.string(), description: z.string().min(10) })).min(5),
    settings: z.strictObject({
      ridge: z.strictObject({ alphas: z.array(z.number()) }),
      lgbm: z.strictObject({ params: z.record(z.string(), z.number()), rounds: z.array(z.number().int()), seeds: z.array(z.number().int()), threads: z.number().int() }),
    }),
  }),
  config: z.strictObject({
    hash: z.string().regex(/^[0-9a-f]{8}$/),
    changes: z.array(z.strictObject({ date: z.iso.date(), stage: z.string().min(10), holdoutSeen: z.boolean(), change: z.string().min(10), reason: z.string().min(10) })),
  }),
  data: z.strictObject({
    hash: z.string().regex(/^[0-9a-f]{12}$/),
    source: z.string(),
    from: z.iso.date(),
    to: z.iso.date(),
    stocks: z.number().int(),
    sessions: z.number().int(),
    universe: z.strictObject({ source: z.string(), license: z.string(), retrievedAt: z.string(), count: z.number().int(), excluded: z.array(z.string()) }),
    integrity: z.record(z.string(), z.unknown()),
  }),
  design: z.strictObject({
    grid: z.strictObject({ start: z.iso.date(), step: z.number().int() }),
    gridDates: z.number().int(),
    horizons: z.array(z.number().int()),
    universe: z.strictObject({ primary: z.string(), robustness: z.string(), minStocksPerDate: z.number().int(), pointInTime: z.boolean() }),
    minPrice: z.number(),
    stocksPerDate: z.record(z.enum(["members", "listed"]), z.strictObject({ min: z.number().int(), median: z.number().int(), max: z.number().int() })),
    walkForward: z.strictObject({ oosFrom: z.iso.date(), refitEvery: z.number().int(), minTrainDates: z.number().int(), innerValidationDates: z.number().int() }),
    windows: z.strictObject({ main: window, holdout: window, subperiods: z.array(window) }),
    test: z.strictObject({ primary: z.strictObject({ model, days: z.number().int() }), baseline: model, alpha: z.number(), power: z.number(), costBpsPerSide: z.number(), exWinnersShare: z.number() }),
  }),
  holdoutUnblinded: z.boolean(),
  results: z.array(result),
  comparisons: z.array(comparison),
  primary: z.strictObject({ model, days: z.number().int(), versusBaseline: comparison, ...gate }),
  power: z.array(z.strictObject({ days: z.number().int(), dates: z.number().int(), sdIc: nullable, minimumDetectableIc: nullable, samplingNoise: nullable })),
  hindsight: z.array(z.strictObject({ from: z.iso.date(), to: z.iso.date(), members: nullable, listed: nullable, market: nullable, equalWeight: nullable })),
  listed: z.array(result),
  checks: z.strictObject({
    model,
    days: z.number().int(),
    shuffledLabels: z.strictObject({ dates: z.number().int(), ic: nullable, t: nullable, p: nullable, icAgainstTrueLabels: nullable }),
    plantedLeak: z.strictObject({ dates: z.number().int(), ic: nullable, t: nullable, p: nullable, labelCorrelation: z.number() }),
    parity: z.strictObject({ rows: z.number().int(), ok: z.boolean().nullable(), largestDifference: nullable }),
  }),
  diagnostics: z.strictObject({
    model,
    days: z.number().int(),
    window,
    tilt: z.array(z.strictObject({ feature: z.string(), correlation: nullable, dates: z.number().int() })),
    featureIc: z.array(z.strictObject({ feature: z.string(), expected: sign, dates: z.number().int(), ic: nullable, t: nullable })),
    sizeTerciles: z.array(z.strictObject({ tercile: z.number().int().min(1).max(3), dates: z.number().int(), stocks: z.number().int().nullable(), ic: nullable, t: nullable })),
    universes: z.record(z.enum(["members", "listed"]), z.strictObject({ ic: nullable, t: nullable, stocksPerDate: z.number().int().nullable() })),
  }),
  basket: z.strictObject({ main: basketPair, holdout: basketPair.nullable() }),
  importance: z.array(z.strictObject({ name: z.string(), share: z.number().min(0).max(1) })),
  live: z
    .strictObject({ asOf: z.iso.date(), models: z.array(z.strictObject({ days: z.number().int(), chosen: z.number(), trainDates: z.number().int(), trainRows: z.number().int(), lastLabel: z.iso.date() })) })
    .nullable(),
});

const quintile = z.number().int().min(1).max(5);
const longTermSchema = z.strictObject({
  asOf: z.iso.date(),
  dataHash: z.string().regex(/^[0-9a-f]{12}$/),
  funds: z.array(
    z.strictObject({
      symbol: z.string(),
      from: z.iso.date(),
      to: z.iso.date(),
      years: z.number().positive(),
      annualReturn: z.number(),
      deepestDrawdown: z.strictObject({
        depth: z.number().max(0),
        peak: z.iso.date(),
        trough: z.iso.date(),
        recovered: z.iso.date().nullable(),
        sessionsToRecover: z.number().int().nullable(),
        longestUnderwaterSessions: z.number().int(),
      }),
      windows: z.array(
        z.strictObject({
          years: z.number().int().positive(),
          windows: z.number().int().positive(),
          positiveShare: z.number().min(0).max(1),
          annualReturn: z.strictObject({ worst: z.number(), p05: z.number(), p25: z.number(), median: z.number(), p75: z.number(), p95: z.number(), best: z.number() }),
          drawdown: z.strictObject({ median: z.number().max(0), worst: z.number().max(0) }),
        }),
      ),
    }),
  ),
  risk: z.strictObject({
    horizon: z.number().int(),
    from: z.iso.date(),
    to: z.iso.date(),
    dates: z.number().int(),
    deepDrawdown: z.number().negative(),
    loss: z.number().negative(),
    persistence: z.strictObject({ dates: z.number().int(), mean: nullable, min: nullable, t: nullable }),
    quintiles: z.array(
      z.strictObject({
        quintile,
        observations: z.number().int(),
        medianVolatility: nullable,
        deepDrawdownShare: z.number().min(0).max(1).nullable(),
        lossShare: z.number().min(0).max(1).nullable(),
        medianDrawdown: nullable,
        medianReturn: nullable,
        medianRealizedVolatility: nullable,
      }),
    ),
    subperiods: z.array(z.strictObject({ from: z.iso.date(), to: z.iso.date(), deepDrawdownShare: z.array(z.number().min(0).max(1).nullable()).length(5) })),
  }),
  quintileBounds: z.tuple([z.number(), z.number(), z.number(), z.number()]),
  drawdownSessions: z.number().int().positive(),
  ranking: z.strictObject({ shown: z.boolean(), verdict: gate.verdict, blockedBy: gate.blockedBy, model, days: z.number().int() }),
  candidates: z.array(
    z.strictObject({
      symbol: z.string().regex(/^[A-Z][A-Z0-9]*(-[A-Z])?$/),
      name: z.string().min(1),
      sector: z.enum(SECTOR_KEYS as [string, ...string[]]),
      quintile,
      volatility: z.number().positive(),
      beta: nullable,
      forecastVolatility: z.number().positive().nullable(),
      maxDrawdown: z.number().max(0).nullable(),
      percentile: z.number().min(0).max(100).optional(),
    }),
  ),
});

describe("lib/ml-research.json", () => {
  it("has the shape the app reads", () => {
    const parsed = researchSchema.safeParse(mlResearchJson);
    expect(parsed.success ? [] : parsed.error.issues.slice(0, 5)).toEqual([]);
  });

  it("was run with the settings pinned in research/config.json", () => {
    expect(research.design.horizons).toEqual(config.horizons);
    expect(research.design.windows).toEqual(config.windows);
    expect(research.design.test).toEqual(config.test);
    expect(research.design.universe.pointInTime).toBe(config.universe.pointInTime);
    expect(research.data.to).toBe(config.data.to);
    expect(research.data.universe.excluded).toEqual(config.data.exclude);
    expect(research.holdoutUnblinded).toBe(true);
    expect(research.design.minPrice).toBe(config.data.minPrice);
  });

  it("carries the config's change log, which the Lab's note under the rule puts in words", () => {
    expect(research.config.changes).toEqual(config.changes);
    // lib/i18n/lab.ts (ml.ruleNote) describes exactly two changes: the adoption condition added before the holdout
    // was opened, and the price floor corrected after it had been seen. Another entry needs another sentence there.
    expect(research.config.changes.map((change) => change.holdoutSeen)).toEqual([false, true]);
    // The note is written by hand from these entries and names the floor's level. An entry edited in place, or another
    // level, fails here: read ml.ruleNote again in both languages, then update the digest.
    expect(createHash("sha256").update(JSON.stringify(config.changes)).digest("hex").slice(0, 12)).toBe("c320e83a75c9");
    expect(config.data.minPrice).toBe(1);
    // The copy itself, in both languages: the heading does not date the whole rule before the results, and the note
    // has a sentence for every entry, on its side of the holdout.
    const stage = { en: { before: /before the holdout was opened/, after: /After the holdout had been seen/ }, zh: { before: /打开留出样本之前/, after: /看过留出样本之后/ } };
    for (const lang of ["en", "zh"] as const) {
      const ml = MESSAGES[lang].lab.ml;
      expect(ml.ruleTitle, lang).not.toMatch(/before the results|结果之前/);
      for (const change of research.config.changes) expect(ml.ruleNote, lang).toMatch(stage[lang][change.holdoutSeen ? "after" : "before"]);
    }
  });

  it("was computed with the split events the corrected price floor needs", () => {
    const { integrity } = research.data;
    expect(integrity.splitEvents).toBeGreaterThan(100);
    expect(integrity.unadjustedSplits).toBe(0);
    // Histories Yahoo scales for an event it lists no split for: few, and none near the floor, or the floor's
    // decisions for them cannot be trusted (the report prints the same test in words).
    const offGrid = z.array(z.strictObject({ symbol: z.string(), sessions: z.number().int().positive(), to: z.iso.date(), lowest: z.number().positive() })).parse(integrity.offGridSymbols);
    expect(offGrid.length).toBeLessThan(10);
    for (const item of offGrid) expect(item.lowest, item.symbol).toBeGreaterThanOrEqual(2 * research.design.minPrice);
  });

  it("has every model at every horizon, in the order of the ladder", () => {
    expect(research.results.map((row) => `${row.model}:${row.days}`)).toEqual(research.design.horizons.flatMap((days) => ML_MODELS.map((m) => `${m}:${days}`)));
    for (const row of research.results) {
      expect(row.signs).toHaveLength(research.design.windows.subperiods.length);
      expect(row.holdout).toBeDefined();
    }
    const primary = mlResult(research, research.primary.model, research.primary.days);
    expect(primary?.holmP).toBe(primary?.p);
    expect(mlResult(research, "lgbm", 5)).toBeNull();
  });

  it("applies its own rule", () => {
    const { primary } = research;
    const row = mlResult(research, primary.model, primary.days)!;
    const c = primary.conditions;
    expect(c.significant).toBe(row.ic !== null && row.p !== null && row.ic > 0 && row.p < primary.alpha);
    expect(c.sameSignEverySubperiod).toBe(row.signs.every((s) => s === 1));
    expect(c.notBelowComposite).toBe((primary.versusBaseline.difference ?? -1) >= 0);
    expect(c.holdoutPositive).toBe((row.holdout?.ic ?? 0) > 0);
    const meets = c.significant && c.sameSignEverySubperiod && c.notBelowComposite && c.holdoutPositive === true;
    if (primary.verdict !== "inverse") expect(primary.verdict).toBe(meets ? "pass" : "inconclusive");
    expect(primary.adopted).toBe(primary.verdict === "pass" && primary.pointInTimeUniverse);
    expect(primary.blockedBy).toBe(primary.verdict === "pass" && !primary.pointInTimeUniverse ? "survivor_universe" : null);
    expect(primary.pointInTimeUniverse).toBe(research.design.universe.pointInTime);
  });

  it("passed the checks on its own harness", () => {
    const { shuffledLabels, plantedLeak, parity } = research.checks;
    expect(Math.abs(shuffledLabels.t ?? 99)).toBeLessThan(2);
    expect(plantedLeak.ic ?? 0).toBeGreaterThan(0.5);
    expect(parity.ok).toBe(true);
    expect(parity.largestDifference ?? 1).toBeLessThan(0.01);
  });

  it("words the outcome from the verdict and the adoption", () => {
    expect(mlStatus({ verdict: "pass", adopted: true })).toBe("adopted");
    expect(mlStatus({ verdict: "pass", adopted: false })).toBe("recorded");
    expect(mlStatus({ verdict: "inconclusive", adopted: false })).toBe("inconclusive");
    expect(mlStatus({ verdict: "inverse", adopted: false })).toBe("inverse");
  });
});

describe("lib/long-term.json", () => {
  it("has the shape the app reads", () => {
    const parsed = longTermSchema.safeParse(longTermJson);
    expect(parsed.success ? [] : parsed.error.issues.slice(0, 5)).toEqual([]);
  });

  it("comes from the same run as the evidence", () => {
    expect(longTerm.dataHash).toBe(research.data.hash);
    expect(longTerm.asOf).toBe(research.data.to);
    expect(longTerm.ranking).toEqual({ shown: research.primary.adopted, verdict: research.primary.verdict, blockedBy: research.primary.blockedBy, model: research.primary.model, days: research.primary.days });
    expect(longTerm.funds.map((fund) => fund.symbol)).toEqual(config.data.funds);
    expect(longTerm.risk.horizon).toBe(config.risk.horizon);
    expect(longTerm.risk.deepDrawdown).toBe(config.risk.deepDrawdown);
    expect(longTerm.drawdownSessions).toBe(config.risk.drawdownSessions);
  });

  it("shows a model percentile only for an adopted ranking", () => {
    for (const row of longTerm.candidates) expect("percentile" in row).toBe(longTerm.ranking.shown);
  });

  it("lists every constituent once, calmest first, in fifths of volatility", () => {
    const rows = longTerm.candidates;
    expect(new Set(rows.map((row) => row.symbol)).size).toBe(rows.length);
    expect(rows.length).toBeGreaterThan(450);
    for (const excluded of research.data.universe.excluded) expect(rows.some((row) => row.symbol === excluded)).toBe(false);
    expect(rows.map((row) => row.volatility)).toEqual([...rows.map((row) => row.volatility)].sort((a, b) => a - b));
    expect(rows.map((row) => row.quintile)).toEqual([...rows.map((row) => row.quintile)].sort((a, b) => a - b));
    const counts = [1, 2, 3, 4, 5].map((q) => rows.filter((row) => row.quintile === q).length);
    expect(Math.max(...counts) - Math.min(...counts)).toBeLessThanOrEqual(1);
    longTerm.quintileBounds.forEach((bound, i) => {
      const below = rows.filter((row) => row.quintile === i + 1).map((row) => row.volatility);
      const above = rows.filter((row) => row.quintile === i + 2).map((row) => row.volatility);
      expect(Math.max(...below)).toBeLessThanOrEqual(bound + 1e-3);
      expect(Math.min(...above)).toBeGreaterThanOrEqual(bound - 1e-3);
    });
  });

  it("orders the risk quintiles and the fund windows", () => {
    expect(longTerm.risk.quintiles.map((row) => row.quintile)).toEqual([1, 2, 3, 4, 5]);
    const volatility = longTerm.risk.quintiles.map((row) => row.medianVolatility ?? 0);
    expect(volatility).toEqual([...volatility].sort((a, b) => a - b));
    for (const fund of longTerm.funds) {
      expect(fund.windows.map((row) => row.years)).toEqual(config.core.years.filter((years) => fund.windows.some((row) => row.years === years)));
      for (const row of fund.windows) {
        const a = row.annualReturn;
        expect([a.worst, a.p05, a.p25, a.median, a.p75, a.p95, a.best]).toEqual([a.worst, a.p05, a.p25, a.median, a.p75, a.p95, a.best].sort((x, y) => x - y));
        expect(row.drawdown.worst).toBeLessThanOrEqual(row.drawdown.median);
      }
    }
    expect(fundWindow(longTerm.funds[0], 10)?.years).toBe(10);
    expect(fundWindow(longTerm.funds[0], 7)).toBeNull();
  });
});
