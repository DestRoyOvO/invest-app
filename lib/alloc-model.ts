// The monthly asset-allocation model (v2), shown on the long-term page as an experiment with a forward ("paper")
// record. research/alloc holds the study: v1 failed its pre-registered holdout test (2020-2026), v2 changed the
// construction after that holdout had been seen, so its backtest is not evidence. The only clean test of v2 is what
// it does after PAPER_START, with these rules frozen. Do not change a rule below without a new pin date.
//
// Pure: the caller passes daily adjusted closes of the sleeves and of BIL (the cash sleeve) on one session calendar.

import { isFiniteNumber } from "./stats";

/** The day the v2 rules were frozen; the paper record starts at the first month end on or after it. */
export const PAPER_START = "2026-12-07";

export const ALLOC_SLEEVES = [
  { key: "us_large", symbol: "SPY" },
  { key: "us_small", symbol: "IWM" },
  { key: "intl_dev", symbol: "EFA" },
  { key: "em", symbol: "EEM" },
  { key: "reit", symbol: "VNQ" },
  { key: "ust_long", symbol: "TLT" },
  { key: "ust_mid", symbol: "IEF" },
  { key: "corp", symbol: "LQD" },
  { key: "gold", symbol: "GLD" },
  { key: "commod", symbol: "DBC" },
] as const;
export type SleeveKey = (typeof ALLOC_SLEEVES)[number]["key"];
export const CASH_SYMBOL = "BIL";
export const ALLOC_SYMBOLS: string[] = [...ALLOC_SLEEVES.map((s) => s.symbol), CASH_SYMBOL];

export interface AllocRules {
  /** Lookbacks of the trend votes, in sessions (1, 3, 6 and 12 months). */
  lookbacks: readonly number[];
  /** Sessions of daily returns behind volatility and covariance. */
  volWindow: number;
  /** The weights are scaled to this annualized volatility forecast, with at most 100% invested. */
  targetVolatility: number;
  /** Cost per side of each rebalance, as a fraction of the value traded. */
  costPerSide: number;
  /** The benchmark's weights: 60/40 in SPY and IEF, rebalanced monthly. */
  benchmark: Readonly<Record<string, number>>;
}

export const ALLOC_RULES: AllocRules = {
  lookbacks: [21, 63, 126, 252],
  volWindow: 63,
  targetVolatility: 0.1,
  costPerSide: 0.001,
  benchmark: { SPY: 0.6, IEF: 0.4 },
};

export type Closes = Record<string, ReadonlyArray<number | null>>;

/**
 * Each series with a missing close replaced by the last one before it (a session one fund has no bar for counts as a
 * day without a move); closes before a series' first price stay null.
 */
export function carryForward(closes: Closes): Closes {
  const out: Record<string, Array<number | null>> = {};
  for (const [symbol, series] of Object.entries(closes)) {
    let last: number | null = null;
    out[symbol] = series.map((value) => {
      if (isFiniteNumber(value) && value > 0) last = value;
      return last;
    });
  }
  return out;
}

/** The model's symbols without a single price in `closes`: with any of them missing, the weights would be wrong. */
export function missingSymbols(closes: Closes): string[] {
  return ALLOC_SYMBOLS.filter((symbol) => !(closes[symbol] ?? []).some((value) => isFiniteNumber(value) && value > 0));
}

export interface AllocTarget {
  /** Index of the month-end session the weights were decided on (they apply from the next session's close). */
  index: number;
  date: number;
  /** Risky weights by ETF symbol; cash gets 1 minus their sum. */
  weights: Record<string, number>;
  cash: number;
  /** Trend votes per symbol (0 to 1), for the sleeves with enough history. */
  votes: Record<string, number>;
}

const SQRT_YEAR = Math.sqrt(252);

function dailyReturns(closes: ReadonlyArray<number | null>, from: number, to: number): number[] | null {
  const out: number[] = [];
  for (let i = from + 1; i <= to; i++) {
    const a = closes[i - 1];
    const b = closes[i];
    if (!isFiniteNumber(a) || !isFiniteNumber(b) || a <= 0) return null;
    out.push(b / a - 1);
  }
  return out;
}

function sampleCov(a: readonly number[], b: readonly number[]): number {
  const n = a.length;
  const ma = a.reduce((s, v) => s + v, 0) / n;
  const mb = b.reduce((s, v) => s + v, 0) / n;
  let s = 0;
  for (let i = 0; i < n; i++) s += (a[i] - ma) * (b[i] - mb);
  return s / (n - 1);
}

function growth(closes: ReadonlyArray<number | null>, from: number, to: number): number | null {
  const a = closes[from];
  const b = closes[to];
  return isFiniteNumber(a) && isFiniteNumber(b) && a > 0 ? b / a - 1 : null;
}

/** Indexes of the last session of every calendar month that has ended before the month of the last session. */
export function completedMonthEnds(dates: readonly number[]): number[] {
  const out: number[] = [];
  const month = (t: number) => {
    const d = new Date(t);
    return d.getUTCFullYear() * 12 + d.getUTCMonth();
  };
  for (let i = 0; i + 1 < dates.length; i++) if (month(dates[i + 1]) !== month(dates[i])) out.push(i);
  return out;
}

/** The v2 target on session index `i`, or null when no sleeve has a year of history there. */
export function targetAt(dates: readonly number[], closes: Closes, i: number, rules: AllocRules = ALLOC_RULES): AllocTarget | null {
  const cash = closes[CASH_SYMBOL] ?? [];
  const longest = Math.max(...rules.lookbacks);
  const eligible: Array<{ symbol: string; vote: number; returns: number[]; vol: number }> = [];
  for (const { symbol } of ALLOC_SLEEVES) {
    const series = closes[symbol];
    if (!series || i - longest < 0) continue;
    const returns = dailyReturns(series, i - rules.volWindow, i);
    if (!returns) continue;
    let votes = 0;
    let complete = true;
    for (const d of rules.lookbacks) {
      const r = growth(series, i - d, i);
      const c = growth(cash, i - d, i);
      if (r === null || c === null) complete = false;
      else if (r - c > 0) votes += 1;
    }
    if (!complete) continue;
    const vol = Math.sqrt(sampleCov(returns, returns)) * SQRT_YEAR;
    if (!(vol > 0)) continue;
    eligible.push({ symbol, vote: votes / rules.lookbacks.length, returns, vol });
  }
  if (eligible.length === 0) return null;
  // Dividing by the sum of 1 / volatility cancels in the scaling below; it keeps the intermediate weights equal to
  // those of research/alloc/v2.py.
  const inverseTotal = eligible.reduce((s, e) => s + 1 / e.vol, 0);
  const held = eligible.filter((e) => e.vote > 0).map((e) => ({ ...e, w: e.vote / e.vol / inverseTotal }));
  const votes = Object.fromEntries(eligible.map((e) => [e.symbol, e.vote]));
  if (held.length === 0) return { index: i, date: dates[i], weights: {}, cash: 1, votes };
  let variance = 0;
  for (const a of held) for (const b of held) variance += a.w * b.w * sampleCov(a.returns, b.returns) * 252;
  const gross = held.reduce((s, e) => s + e.w, 0);
  const forecast = Math.sqrt(Math.max(variance, 0));
  const scale = forecast > 0 ? Math.min(1 / gross, rules.targetVolatility / forecast) : 1 / gross;
  const weights = Object.fromEntries(held.map((e) => [e.symbol, e.w * scale]));
  const risky = Object.values(weights).reduce((s, w) => s + w, 0);
  return { index: i, date: dates[i], weights, cash: 1 - risky, votes };
}

export interface PaperPoint {
  date: number;
  model: number;
  benchmark: number;
}

export interface PaperRecord {
  /**
   * The session the paper book was formed on: the one after the first month end on or after PAPER_START, at its close.
   * Null until that session exists.
   */
  start: number | null;
  /** Growth of 1 for the model and for 60/40 from the start, one point per session. */
  points: PaperPoint[];
  /** Monthly targets from the start, oldest first. */
  targets: AllocTarget[];
}

/**
 * Daily value of a book that takes `targets[k]` at the close of the session after its month end, drifts with prices,
 * pays the cost per side on what it trades and earns BIL's return on cash. Returns one value per session from the
 * first application on.
 */
function simulate(dates: readonly number[], closes: Closes, targets: readonly AllocTarget[], rules: AllocRules = ALLOC_RULES): number[] {
  if (targets.length === 0) return [];
  const apply = new Map(targets.map((t) => [t.index + 1, t]));
  const first = targets[0].index + 1;
  const symbols = ALLOC_SYMBOLS.filter((s) => s !== CASH_SYMBOL);
  let w: Record<string, number> = {};
  let cash = 1;
  let value = 1;
  const out: number[] = [];
  for (let i = first; i < dates.length; i++) {
    if (i > first) {
      let gross = 0;
      const next: Record<string, number> = {};
      for (const s of symbols) {
        if (!w[s]) continue;
        const r = growth(closes[s] ?? [], i - 1, i) ?? 0;
        next[s] = w[s] * (1 + r);
        gross += next[s];
      }
      const c = cash * (1 + (growth(closes[CASH_SYMBOL] ?? [], i - 1, i) ?? 0));
      gross += c;
      value *= gross;
      for (const s of Object.keys(next)) next[s] /= gross;
      w = next;
      cash = c / gross;
    }
    const target = apply.get(i);
    if (target) {
      const traded = symbols.reduce((s, sym) => s + Math.abs((target.weights[sym] ?? 0) - (w[sym] ?? 0)), 0);
      value *= 1 - rules.costPerSide * traded;
      w = { ...target.weights };
      cash = target.cash;
    }
    out.push(value);
  }
  return out;
}

/**
 * The forward record: v2 and 60/40 from the first month end on or after PAPER_START. It is computed from the price
 * history on every visit, with the rules above frozen, not read from a stored log: the history must reach back a year
 * before the start (the 5-year range the panel asks for does until early 2031).
 */
export function paperRecord(dates: readonly number[], rawCloses: Closes, start = PAPER_START, rules: AllocRules = ALLOC_RULES): PaperRecord {
  const closes = carryForward(rawCloses);
  const from = Date.parse(`${start}T00:00:00Z`);
  const ends = completedMonthEnds(dates).filter((i) => dates[i] >= from);
  const targets = ends.map((i) => targetAt(dates, closes, i, rules)).filter((t): t is AllocTarget => t !== null);
  if (targets.length === 0) return { start: null, points: [], targets: [] };
  const bench = targets.map((t) => ({ ...t, weights: { ...rules.benchmark }, cash: 0 }));
  const model = simulate(dates, closes, targets, rules);
  const benchmark = simulate(dates, closes, bench, rules);
  const first = targets[0].index + 1;
  return {
    start: dates[first],
    points: model.map((m, k) => ({ date: dates[first + k], model: m, benchmark: benchmark[k] })),
    targets,
  };
}

/** This month's weights: the target of the last completed month end. */
export function currentTarget(dates: readonly number[], rawCloses: Closes, rules: AllocRules = ALLOC_RULES): AllocTarget | null {
  const closes = carryForward(rawCloses);
  const ends = completedMonthEnds(dates);
  for (let k = ends.length - 1; k >= 0; k--) {
    const t = targetAt(dates, closes, ends[k], rules);
    if (t) return t;
  }
  return null;
}
