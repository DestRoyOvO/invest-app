// Risk advice for the portfolio page's Advice tab: what the measured risk of today's holdings suggests doing, as
// plain checks with fixed thresholds. Every input is something the app forecasts well (volatility, beta, correlation;
// docs/factor-research.md, docs/ml-model.md); nothing here forecasts returns, so the advice is about sizing and
// concentration, never about which stock will do better.
//
// Pure: the caller passes the risk report of lib/portfolio-analytics.ts and each holding's asset class.

import type { PositionRisk, RiskReport } from "./portfolio-analytics";
import { effectivePositions } from "./risk";
import { isFiniteNumber } from "./stats";

/**
 * Thresholds, fixed before use and not fitted to anything. They are rules of thumb for a diversified personal
 * portfolio; docs/portfolio-advice.md gives the reason for each.
 */
export const ADVICE_RULES = {
  /** A rebalance line appears when the equal-risk weight differs from today's by at least this much (absolute). */
  rebalanceBand: 0.05,
  /** One holding above this share of value. */
  maxWeight: 0.25,
  /** One holding above this share of the variance. */
  maxRiskShare: 0.35,
  /** Two holdings whose daily returns correlate at least this much... */
  pairCorrelation: 0.8,
  /** ...and together hold at least this share of value. */
  pairWeight: 0.3,
  /** Holdings' beta to SPY above this. */
  maxBeta: 1.3,
  /** Holdings' annualized volatility above this (SPY's long-run average is about 0.19). */
  maxVolatility: 0.25,
  /** Fewer effective positions (1 / sum of squared weights) than this. */
  minEffective: 5,
  /** Value-weighted chance of a 30% fall within a year at or above this. */
  maxDeepDrawdownChance: 0.35,
} as const;

/**
 * How often an S&P 500 stock fell 30% or more from a peak, or lost 20% or more, within the year after a date, by the
 * quintile of its trailing one-year volatility on that date (2000-2025, 310 dates; research/mlrank/risk.py, the
 * long-term page). `bounds` are today's quintile edges. Copied from lib/long-term.json so this page does not load the
 * whole file; lib/portfolio-advice.test.ts checks the copy.
 */
export const YEAR_AHEAD_RISK = {
  bounds: [0.24446, 0.29644, 0.35199, 0.44761],
  deepDrawdown: -0.3,
  loss: -0.2,
  quintiles: [
    { deepDrawdownShare: 0.1293, lossShare: 0.0627 },
    { deepDrawdownShare: 0.17381, lossShare: 0.07716 },
    { deepDrawdownShare: 0.23641, lossShare: 0.10069 },
    { deepDrawdownShare: 0.31692, lossShare: 0.11996 },
    { deepDrawdownShare: 0.47398, lossShare: 0.17263 },
  ],
} as const;

/** 1 to 5: the volatility quintile among today's S&P 500 stocks. */
export function volatilityQuintile(volatility: number): 1 | 2 | 3 | 4 | 5 {
  const index = YEAR_AHEAD_RISK.bounds.findIndex((edge) => volatility < edge);
  return (index < 0 ? 5 : index + 1) as 1 | 2 | 3 | 4 | 5;
}

export interface PositionAdvice {
  symbol: string;
  value: number;
  weight: number;
  volatility: number | null;
  /** The weight that gives every analyzed holding the same volatility budget (inverse volatility), or null. */
  equalRiskWeight: number | null;
  /** equalRiskWeight - weight. */
  delta: number | null;
  /** delta in the portfolio's base currency. */
  deltaAmount: number | null;
  action: "trim" | "add" | "hold";
  /** Stocks only: the volatility quintile and how often such stocks fell 30% / lost 20% within a year. */
  quintile: 1 | 2 | 3 | 4 | 5 | null;
  deepDrawdownChance: number | null;
  lossChance: number | null;
}

export type AdviceCheck =
  | { kind: "weight"; symbol: string; weight: number }
  | { kind: "riskShare"; symbol: string; riskShare: number; weight: number }
  | { kind: "pair"; a: string; b: string; r: number; weight: number }
  | { kind: "beta"; beta: number }
  | { kind: "volatility"; volatility: number }
  | { kind: "effective"; effective: number; positions: number }
  | { kind: "deepDrawdown"; chance: number };

export interface PortfolioAdvice {
  positions: PositionAdvice[];
  checks: AdviceCheck[];
  /** Positions whose equal-risk weight is at least the band away from today's: the rebalance list, largest first. */
  rebalance: PositionAdvice[];
  /** Value-weighted chance of a 30% fall within a year over the stocks that have one, and the value share it covers. */
  deepDrawdownChance: number | null;
  stockCoverage: number;
}

/** Inverse-volatility weights over the positions with a volatility; null for the others. */
export function equalRiskWeights(volatilities: ReadonlyArray<number | null>): Array<number | null> {
  const inverse = volatilities.map((v) => (isFiniteNumber(v) && v > 0 ? 1 / v : null));
  const total = inverse.reduce<number>((sum, v) => sum + (v ?? 0), 0);
  return inverse.map((v) => (v === null || !(total > 0) ? null : v / total));
}

/**
 * The advice for the analyzed holdings. `isStock(symbol)` says whether a holding is a single company (the year-ahead
 * table describes S&P 500 stocks, so funds, crypto and the rest get no chance figure).
 */
export function portfolioAdvice(report: RiskReport, isStock: (symbol: string) => boolean, rules = ADVICE_RULES): PortfolioAdvice {
  const rows: readonly PositionRisk[] = report.positions;
  // Only positions with a volatility take part in the equal-risk weights; their weights are renormalized among them.
  const covered = rows.filter((p) => isFiniteNumber(p.volatility) && (p.volatility as number) > 0);
  const coveredValue = covered.reduce((sum, p) => sum + p.value, 0);
  const targets = equalRiskWeights(covered.map((p) => p.volatility));
  const targetOf = new Map(covered.map((p, i) => [p.symbol, targets[i]]));

  const positions: PositionAdvice[] = rows.map((p) => {
    const target = targetOf.get(p.symbol) ?? null;
    const weight = coveredValue > 0 && targetOf.has(p.symbol) ? p.value / coveredValue : p.weight;
    const delta = target === null ? null : target - weight;
    const stock = isStock(p.symbol) && isFiniteNumber(p.volatility);
    const quintile = stock ? volatilityQuintile(p.volatility as number) : null;
    const row = quintile ? YEAR_AHEAD_RISK.quintiles[quintile - 1] : null;
    return {
      symbol: p.symbol,
      value: p.value,
      weight: p.weight,
      volatility: p.volatility,
      equalRiskWeight: target,
      delta,
      deltaAmount: delta === null ? null : delta * coveredValue,
      action: delta === null || Math.abs(delta) < rules.rebalanceBand ? "hold" : delta < 0 ? "trim" : "add",
      quintile,
      deepDrawdownChance: row?.deepDrawdownShare ?? null,
      lossChance: row?.lossShare ?? null,
    };
  });

  const stocks = positions.filter((p) => p.deepDrawdownChance !== null);
  const stockWeight = stocks.reduce((sum, p) => sum + p.weight, 0);
  const deepDrawdownChance = stockWeight > 0 ? stocks.reduce((sum, p) => sum + p.weight * (p.deepDrawdownChance as number), 0) / stockWeight : null;

  const checks: AdviceCheck[] = [];
  for (const p of [...rows].sort((a, b) => b.weight - a.weight)) {
    if (p.weight > rules.maxWeight) checks.push({ kind: "weight", symbol: p.symbol, weight: p.weight });
  }
  for (const p of [...rows].sort((a, b) => (b.riskShare ?? 0) - (a.riskShare ?? 0))) {
    if (p.riskShare !== null && p.riskShare > rules.maxRiskShare && rows.length > 1) checks.push({ kind: "riskShare", symbol: p.symbol, riskShare: p.riskShare, weight: p.weight });
  }
  const weightOf = new Map(rows.map((p) => [p.symbol, p.weight]));
  for (const pair of report.correlation.high) {
    const weight = (weightOf.get(pair.a) ?? 0) + (weightOf.get(pair.b) ?? 0);
    if (pair.r >= rules.pairCorrelation && weight >= rules.pairWeight) checks.push({ kind: "pair", a: pair.a, b: pair.b, r: pair.r, weight });
  }
  if (isFiniteNumber(report.beta) && report.beta > rules.maxBeta) checks.push({ kind: "beta", beta: report.beta });
  if (isFiniteNumber(report.volatility) && report.volatility > rules.maxVolatility) checks.push({ kind: "volatility", volatility: report.volatility });
  const effective = effectivePositions(rows.map((p) => p.value));
  if (effective !== null && effective < rules.minEffective) checks.push({ kind: "effective", effective, positions: rows.length });
  if (deepDrawdownChance !== null && deepDrawdownChance >= rules.maxDeepDrawdownChance) checks.push({ kind: "deepDrawdown", chance: deepDrawdownChance });

  const rebalance = positions.filter((p) => p.action !== "hold").sort((a, b) => Math.abs(b.delta ?? 0) - Math.abs(a.delta ?? 0));
  return { positions, checks, rebalance, deepDrawdownChance, stockCoverage: stockWeight };
}
