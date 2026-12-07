// Pure logic of the long-term page's basket: which names are in it, how it reads from and writes to the address bar,
// and its risk over the last year, computed with the same code as the portfolio page (lib/portfolio-analytics.ts) on
// equal amounts in each name. Tested in basket.test.ts.

import type { LongTermCandidate } from "@/lib/ml-research";
import type { ValuedPosition } from "@/lib/portfolio";
import { analyzeRisk, BENCHMARK, MAX_ANALYZED, type RiskReport } from "@/lib/portfolio-analytics";
import { annualizedVolatility, dailyReturns, type AlignedCloses } from "@/lib/risk";
import type { SectorKey } from "@/types/api";

/** /api/history takes 25 symbols: the basket plus the benchmark. */
export const MAX_BASKET = MAX_ANALYZED;

/** The starter chip: this many of the calmest constituents, at most this many from one sector. */
export const STARTER_SIZE = 10;
export const STARTER_PER_SECTOR = 2;

/** The address bar's parameter: /long-term?basket=KO,PG,JNJ. */
export const BASKET_PARAM = "basket";

/** The calmest `size` constituents by trailing volatility with at most `perSector` from one sector; ties by symbol. */
export function starterBasket(candidates: readonly LongTermCandidate[], size = STARTER_SIZE, perSector = STARTER_PER_SECTOR): string[] {
  const sorted = [...candidates].sort((a, b) => a.volatility - b.volatility || a.symbol.localeCompare(b.symbol));
  const taken = new Map<SectorKey, number>();
  const out: string[] = [];
  for (const row of sorted) {
    const used = taken.get(row.sector) ?? 0;
    if (used >= perSector) continue;
    taken.set(row.sector, used + 1);
    out.push(row.symbol);
    if (out.length === size) break;
  }
  return out;
}

/** The basket with `symbol` added or removed. `full` says an add was refused because the basket is at its limit. */
export function toggleSymbol(basket: readonly string[], symbol: string, max = MAX_BASKET): { basket: string[]; full: boolean } {
  if (basket.includes(symbol)) return { basket: basket.filter((s) => s !== symbol), full: false };
  if (basket.length >= max) return { basket: [...basket], full: true };
  return { basket: [...basket, symbol], full: false };
}

/** Symbols of a ?basket= value that the page knows, in order, without repeats, at most `max`. */
export function parseBasketParam(value: string | null | undefined, known: ReadonlySet<string>, max = MAX_BASKET): string[] {
  const out: string[] = [];
  for (const part of (value ?? "").split(",")) {
    const symbol = part.trim().toUpperCase();
    if (symbol && known.has(symbol) && !out.includes(symbol)) out.push(symbol);
    if (out.length === max) break;
  }
  return out;
}

/** The query string for a basket ("" when it is empty). Symbols are letters, digits and dashes, so nothing needs escaping. */
export function basketQuery(basket: readonly string[]): string {
  return basket.length > 0 ? `${BASKET_PARAM}=${basket.join(",")}` : "";
}

/** One position per name that has a close, each worth the same amount at its latest close. */
export function equalPositions(symbols: readonly string[], history: AlignedCloses): ValuedPosition[] {
  const out: ValuedPosition[] = [];
  for (const symbol of symbols) {
    const closes = history.closes[symbol] ?? [];
    let price: number | null = null;
    for (let i = closes.length - 1; i >= 0 && price === null; i--) {
      const close = closes[i];
      if (typeof close === "number" && Number.isFinite(close) && close > 0) price = close;
    }
    if (price === null) continue;
    out.push({ symbol, shares: 1 / price, cost: price, price, currency: "USD", value: 1, costBasis: 1, pnl: 0, pnlPct: 0, dayPnl: null, weight: null });
  }
  return out;
}

export interface BasketRisk {
  report: RiskReport;
  /** The benchmark's annualized volatility over the same sessions, for scale. */
  marketVolatility: number | null;
  /** Names of the basket without a single close in the history; they are left out of the report. */
  missing: string[];
}

/** Risk of equal amounts in each name over the history's last year of sessions (see analyzeRisk). */
export function basketRisk(symbols: readonly string[], history: AlignedCloses, benchmark = BENCHMARK): BasketRisk {
  const positions = equalPositions(symbols, history);
  const priced = new Set(positions.map((position) => position.symbol));
  const report = analyzeRisk(positions, history, benchmark);
  return { report, marketVolatility: annualizedVolatility(dailyReturns(report.benchmark)), missing: symbols.filter((symbol) => !priced.has(symbol)) };
}

/** How many of the basket's names sit in each fifth of trailing volatility, calmest first. */
export function quintileCounts(symbols: readonly string[], bySymbol: ReadonlyMap<string, LongTermCandidate>): [number, number, number, number, number] {
  const counts: [number, number, number, number, number] = [0, 0, 0, 0, 0];
  for (const symbol of symbols) {
    const row = bySymbol.get(symbol);
    if (row) counts[row.quintile - 1] += 1;
  }
  return counts;
}

export interface SectorCount {
  sector: SectorKey;
  count: number;
  /** Share of the basket's known names. */
  share: number;
}

/** The basket's names per sector, largest first; ties in the order the sectors first appear. */
export function sectorCounts(symbols: readonly string[], bySymbol: ReadonlyMap<string, LongTermCandidate>): SectorCount[] {
  const counts = new Map<SectorKey, number>();
  let total = 0;
  for (const symbol of symbols) {
    const row = bySymbol.get(symbol);
    if (!row) continue;
    counts.set(row.sector, (counts.get(row.sector) ?? 0) + 1);
    total += 1;
  }
  return [...counts.entries()].map(([sector, count]) => ({ sector, count, share: count / total })).sort((a, b) => b.count - a.count);
}
