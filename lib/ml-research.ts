// The offline ML ranking study as the app reads it: lib/ml-research.json (the evidence, shown in the factor lab) and
// lib/long-term.json (the long-term page's data). Both are written by `python -m mlrank.run research --unblind`
// (research/, docs/ml-model.md); lib/ml-research.test.ts checks the committed files against these shapes and against
// each other. Types and small pure helpers only: the JSON itself is imported by the page that shows it, so a page
// never bundles a file it does not render.

import type { SectorKey } from "@/types/api";

export interface DateWindow {
  from: string;
  to: string;
}

export type MlModelKey = "composite" | "ridge" | "lgbm";

/** The models in the order the tables list them: each must beat the one before it to earn its place. */
export const ML_MODELS: readonly MlModelKey[] = ["composite", "ridge", "lgbm"];

/** Outcome of the statistical rule. A pass is adopted only on a point-in-time universe (see MlGate.adopted). */
export type MlVerdict = "pass" | "inconclusive" | "inverse";

export type MlSign = 1 | -1 | 0;

/** Statistics a window of any length can support. */
export interface MlWindowSummary {
  /** Non-overlapping signal dates. */
  dates: number;
  /** Mean cross-sectional rank IC on those dates. */
  ic: number | null;
  sd: number | null;
  t: number | null;
  p: number | null;
  /** The IC on every signal date, with a Newey-West t. */
  allDates: { dates: number; ic: number | null; t: number | null };
  /** Highest minus lowest prediction quintile, mean excess return per holding period. */
  spread: number | null;
  spreadT: number | null;
  topExcess: number | null;
  turnover: number | null;
  /** The top quintile's excess return over the cross-section after costs on its turnover, per year. */
  netTopExcessAnnual: number | null;
  stocksPerDate: number | null;
}

export interface MlResult extends MlWindowSummary {
  model: MlModelKey;
  /** Holding period in sessions. */
  days: number;
  /** Lowest and highest t when the non-overlapping grid starts one or more signal dates later. */
  phaseT: [number, number] | null;
  subperiodIc: Array<number | null>;
  signs: MlSign[];
  topExcessT: number | null;
  sectorNeutralIc: number | null;
  betaAdjustedIc: number | null;
  exWinnersIc: number | null;
  /** Holm-adjusted p over the secondary tests; the primary test's own p for the primary cell. */
  holmP: number | null;
  bhQ: number | null;
  /** How often each hyperparameter value was chosen across the refits (fitted models only). */
  chosen?: Record<string, number>;
  holdout?: MlWindowSummary;
}

export interface MlComparison {
  a: MlModelKey;
  b: MlModelKey;
  days: number;
  dates: number;
  /** Mean of (IC of a minus IC of b) on the dates both have. */
  difference: number | null;
  t: number | null;
  p: number | null;
}

export interface MlGate {
  verdict: MlVerdict;
  /** True only for a pass on a point-in-time universe: the one case in which the app shows the ranking. */
  adopted: boolean;
  /** Why a pass is not adopted. */
  blockedBy: "survivor_universe" | null;
  pointInTimeUniverse: boolean;
  alpha: number;
  conditions: {
    significant: boolean;
    sameSignEverySubperiod: boolean;
    notBelowComposite: boolean;
    /** Null while the holdout window is blind. */
    holdoutPositive: boolean | null;
  };
  rule: string;
}

export interface MlPathStats {
  annualReturn: number | null;
  volatility: number | null;
  maxDrawdown: number;
}

export interface MlBasket {
  size: number;
  maxPerSector: number;
  rebalanceSessions: number;
  costBpsPerSide: number;
  from: string;
  to: string;
  periods: number;
  basket: MlPathStats;
  /** The same cross-section in equal weights on the same dates, without costs. */
  universe: MlPathStats;
  equalWeightFund: MlPathStats;
  marketFund: MlPathStats;
  turnover: number | null;
  sectorsHeld: number;
  excess: {
    perPeriod: number | null;
    annual: number | null;
    t: number | null;
    p: number | null;
    annualInterval: [number, number] | null;
    beatShare: number;
    trackingError: number;
    informationRatio: number | null;
  };
}

export type MlBasketPair = Record<"lgbm" | "composite", MlBasket>;

export interface MlResearch {
  model: {
    name: string;
    version: string;
    features: Array<{ name: string; description: string }>;
    settings: {
      ridge: { alphas: number[] };
      lgbm: { params: Record<string, number>; rounds: number[]; seeds: number[]; threads: number };
    };
  };
  /** changes: what was altered after the settings were pinned. holdoutSeen: the holdout had been evaluated by then. */
  config: { hash: string; changes: Array<{ date: string; stage: string; holdoutSeen: boolean; change: string; reason: string }> };
  data: {
    hash: string;
    source: string;
    from: string;
    to: string;
    stocks: number;
    sessions: number;
    universe: { source: string; license: string; retrievedAt: string; count: number; excluded: string[] };
    integrity: Record<string, unknown>;
  };
  design: {
    grid: { start: string; step: number };
    gridDates: number;
    horizons: number[];
    universe: { primary: string; robustness: string; minStocksPerDate: number; pointInTime: boolean };
    /** Lowest close, in dollars as traded on the day, at which a stock enters a cross-section. */
    minPrice: number;
    stocksPerDate: Record<"members" | "listed", { min: number; median: number; max: number }>;
    walkForward: { oosFrom: string; refitEvery: number; minTrainDates: number; innerValidationDates: number };
    windows: { main: DateWindow; holdout: DateWindow; subperiods: DateWindow[] };
    test: { primary: { model: MlModelKey; days: number }; baseline: MlModelKey; alpha: number; power: number; costBpsPerSide: number; exWinnersShare: number };
  };
  holdoutUnblinded: boolean;
  results: MlResult[];
  comparisons: MlComparison[];
  primary: MlGate & { model: MlModelKey; days: number; versusBaseline: MlComparison };
  power: Array<{ days: number; dates: number; sdIc: number | null; minimumDetectableIc: number | null; samplingNoise: number | null }>;
  hindsight: Array<DateWindow & { members: number | null; listed: number | null; market: number | null; equalWeight: number | null }>;
  /** The primary horizon repeated on the universe without the membership condition. */
  listed: MlResult[];
  checks: {
    model: MlModelKey;
    days: number;
    shuffledLabels: { dates: number; ic: number | null; t: number | null; p: number | null; icAgainstTrueLabels: number | null };
    plantedLeak: { dates: number; ic: number | null; t: number | null; p: number | null; labelCorrelation: number };
    parity: { rows: number; ok: boolean | null; largestDifference: number | null };
  };
  /** Descriptive, added after the main window was seen; no part of the rule. */
  diagnostics: {
    model: MlModelKey;
    days: number;
    window: DateWindow;
    tilt: Array<{ feature: string; correlation: number | null; dates: number }>;
    featureIc: Array<{ feature: string; expected: MlSign; dates: number; ic: number | null; t: number | null }>;
    sizeTerciles: Array<{ tercile: 1 | 2 | 3; dates: number; stocks: number | null; ic: number | null; t: number | null }>;
    universes: Record<"members" | "listed", { ic: number | null; t: number | null; stocksPerDate: number | null }>;
  };
  basket: { main: MlBasketPair; holdout: MlBasketPair | null };
  importance: Array<{ name: string; share: number }>;
  live: { asOf: string; models: Array<{ days: number; chosen: number; trainDates: number; trainRows: number; lastLabel: string }> } | null;
}

/** How the lab and the long-term page word the outcome. */
export type MlStatus = "adopted" | "recorded" | "inconclusive" | "inverse";

/** "recorded": the ranking met the statistical rule but is not adopted, because the universe is not point-in-time. */
export function mlStatus(gate: Pick<MlGate, "verdict" | "adopted">): MlStatus {
  if (gate.verdict === "pass") return gate.adopted ? "adopted" : "recorded";
  return gate.verdict;
}

export function mlResult(research: Pick<MlResearch, "results">, model: MlModelKey, days: number): MlResult | null {
  return research.results.find((row) => row.model === model && row.days === days) ?? null;
}

// ---------------------------------------------------------------------------
// Long-term page
// ---------------------------------------------------------------------------

/** Outcomes of every window of one length in a fund's history (windows start every 21 sessions and overlap). */
export interface FundWindow {
  years: number;
  windows: number;
  /** Share of the windows that ended above their start. */
  positiveShare: number;
  /** Annualized return across the windows. */
  annualReturn: { worst: number; p05: number; p25: number; median: number; p75: number; p95: number; best: number };
  /** Deepest peak-to-trough fall inside a window. */
  drawdown: { median: number; worst: number };
}

export interface FundHistory {
  symbol: string;
  from: string;
  to: string;
  years: number;
  annualReturn: number;
  deepestDrawdown: {
    depth: number;
    peak: string;
    trough: string;
    recovered: string | null;
    sessionsToRecover: number | null;
    longestUnderwaterSessions: number;
  };
  windows: FundWindow[];
}

export interface RiskQuintile {
  /** 1 = the calmest fifth by trailing one-year volatility. */
  quintile: 1 | 2 | 3 | 4 | 5;
  observations: number;
  medianVolatility: number | null;
  /** Share that fell `deepDrawdown` or more from a peak within the horizon. */
  deepDrawdownShare: number | null;
  /** Share that ended the horizon down `loss` or more. */
  lossShare: number | null;
  medianDrawdown: number | null;
  medianReturn: number | null;
  medianRealizedVolatility: number | null;
}

export interface LongHorizonRisk {
  horizon: number;
  from: string;
  to: string;
  dates: number;
  deepDrawdown: number;
  loss: number;
  /** Rank correlation of trailing with realized volatility on non-overlapping dates. */
  persistence: { dates: number; mean: number | null; min: number | null; t: number | null };
  quintiles: RiskQuintile[];
  subperiods: Array<DateWindow & { deepDrawdownShare: Array<number | null> }>;
}

export interface LongTermCandidate {
  symbol: string;
  name: string;
  sector: SectorKey;
  /** Quintile of trailing one-year volatility among today's constituents, 1 = calmest. */
  quintile: 1 | 2 | 3 | 4 | 5;
  /** Annualized volatility of the last 252 daily returns. */
  volatility: number;
  /** Beta of the last 252 daily returns to SPY. */
  beta: number | null;
  /** The app's volatility forecast (lib/risk-forecast.ts). */
  forecastVolatility: number | null;
  /** Deepest peak-to-trough fall of the last LongTermData.drawdownSessions sessions. */
  maxDrawdown: number | null;
  /** The ranking model's percentile; present only when the ranking is adopted. */
  percentile?: number;
}

export interface LongTermData {
  asOf: string;
  dataHash: string;
  funds: FundHistory[];
  risk: LongHorizonRisk;
  /** Volatility at the boundaries between the quintiles, lowest first. */
  quintileBounds: [number, number, number, number];
  /** Sessions the candidates' deepest fall looks back over (1260, five years). */
  drawdownSessions: number;
  ranking: { shown: boolean; verdict: MlVerdict; blockedBy: "survivor_universe" | null; model: MlModelKey; days: number };
  candidates: LongTermCandidate[];
}

export function fundWindow(fund: FundHistory, years: number): FundWindow | null {
  return fund.windows.find((row) => row.years === years) ?? null;
}
