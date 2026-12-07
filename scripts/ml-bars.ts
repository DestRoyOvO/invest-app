/**
 * Daily bars for the offline ML ranking research (npm run ml:bars).
 *
 * Downloads Yahoo daily charts for every constituent of research/universe/sp500.json plus the benchmark funds into a
 * cache directory outside the repository, in the cache format of npm run evaluate (one JSON file per symbol, see
 * scripts/evaluate-signal.ts). The Python research in research/ reads that cache and never talks to Yahoo itself.
 *
 * Each file also holds the symbol's split events, from the same answer as its bars. Yahoo's prices are divided by
 * every split up to the download, so the research multiplies them back to get the price as it traded on a past day
 * (its price floor); a file without the events is downloaded again. An answer is refused when one of its split
 * events cannot be read or when it no longer lists a split the cache file holds: stored as it is, either would
 * quietly put the adjusted price back in place of the traded one. Yahoo also scales a few histories for a spin-off
 * without listing any event, which no list can undo; the Python side lists those symbols.
 *
 * Identity checks, because the notebooks this replaces trained on files that held another ticker's prices:
 *   - a chart is stored only when the symbol in Yahoo's own answer is the symbol that was asked for;
 *   - every symbol's completed bars must end on the market's last completed session;
 *   - the last completed close before a live quote's session is compared with that quote's previous close, which
 *     comes from a separate batched request.
 * The run exits with code 1 when a download fails or a check does not hold. manifest.json in the cache directory
 * records what was downloaded and what the checks found.
 *
 * Usage: npm run ml:bars -- [--universe research/universe/sp500.json] [--cache <dir>] [--from 1998-01-01]
 *                           [--benchmarks-from 1990-01-01] [--force] [--offline]
 *   --force    download again even when a symbol's cache file is less than 20 hours old
 *   --offline  no downloads: only run the checks on the cache and rewrite the manifest
 */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

import YahooFinance from "yahoo-finance2";

import { normalizeBars, normalizeSplits, type DailyBar, type RawChart, type SplitEvent } from "../lib/bars";
import { dropFormingBar } from "../lib/evaluation";

import type { UniverseFile } from "./ml-universe";

/** Outside the repository and apart from the cache of npm run evaluate, whose files start in 2013. */
export const RESEARCH_CACHE_DIR = join(homedir(), ".cache", "investseek", "research-bars");

/** The market, the equal-weight S&P 500 and the Nasdaq 100 funds: benchmarks and the long-term page's core holdings. */
export const BENCHMARKS = ["SPY", "RSP", "QQQ"] as const;

const FRESH_MS = 20 * 3_600_000;
const QUOTE_BATCH = 100;
/** Largest relative gap between a bar's close and the quote's previous close that still counts as the same price. */
export const QUOTE_TOLERANCE = 0.005;

export interface CacheFile {
  symbol: string;
  fetchedAt: string;
  from: string;
  bars: DailyBar[];
  /** Every split Yahoo lists for the symbol, oldest first. The bars are adjusted for all of them. */
  splits: SplitEvent[];
}

export interface ManifestEntry {
  symbol: string;
  bars: number;
  first: string | null;
  last: string | null;
  /** Split events stored with the bars; null when the file holds no list of them. */
  splits: number | null;
}

export interface Manifest {
  createdAt: string;
  from: string;
  benchmarksFrom: string;
  benchmarks: string[];
  /** The market's last completed session: every symbol's bars end here. */
  lastSession: string | null;
  symbols: ManifestEntry[];
  quoteCheck: { checked: number; withoutQuote: string[]; mismatched: Array<{ symbol: string; bar: number; quote: number }> };
}

const isoDay = (t: number) => new Date(t).toISOString().slice(0, 10);

function cachePath(dir: string, symbol: string): string {
  return join(dir, `${symbol}.json`);
}

/** A cache file as stored: one written before the split events were kept has none. */
export type StoredFile = Omit<CacheFile, "splits"> & { splits?: SplitEvent[] };

function readCache(dir: string, symbol: string): StoredFile | null {
  const path = cachePath(dir, symbol);
  if (!existsSync(path)) return null;
  const file = JSON.parse(readFileSync(path, "utf8")) as StoredFile;
  if (file.symbol !== symbol) throw new Error(`${path} holds ${String(file.symbol)}, not ${symbol}.`);
  return file;
}

/** A symbol is downloaded when it has no file, the file starts elsewhere, holds no split events or is a day old. */
export function needsDownload(file: StoredFile | null, from: string, now: number): boolean {
  return !file || file.from !== from || !Array.isArray(file.splits) || now - Date.parse(file.fetchedAt) > FRESH_MS;
}

/** How many split entries an answer lists, readable or not (an array, or an object keyed by timestamp). */
function listedSplits(chart: RawChart): number {
  const value: unknown = chart.events?.splits;
  return Array.isArray(value) ? value.length : value && typeof value === "object" ? Object.keys(value).length : 0;
}

/**
 * The cache file of one answer: its bars and the split events those bars are adjusted for. Throws when Yahoo answered
 * for another symbol or sent no bars, so nothing is stored under a name it does not belong to. It also throws when
 * the split events cannot be trusted: an entry that cannot be read, or, against the file being replaced (`previous`,
 * same `from`), a split that file holds and the answer no longer lists. The prices are adjusted for every split
 * whether the list says so or not, and an incomplete list would be stored as a complete one.
 */
export function cacheFileOf(symbol: string, from: string, fetchedAt: string, chart: RawChart, previous: Pick<StoredFile, "from" | "splits"> | null = null): CacheFile {
  const answered = answeredSymbol(chart);
  if (answered !== symbol) throw new Error(`asked for ${symbol}, Yahoo answered for ${answered ?? "no symbol"}`);
  const file: CacheFile = { symbol, fetchedAt, from, bars: normalizeBars(chart), splits: normalizeSplits(chart) };
  if (file.bars.length === 0) throw new Error("no bars");
  const listed = listedSplits(chart);
  if (listed !== file.splits.length) throw new Error(`Yahoo lists ${listed} split events and ${file.splits.length} could be read`);
  if (previous?.from === from && Array.isArray(previous.splits)) {
    const lost = previous.splits.find((old) => !file.splits.some((now) => now.t === old.t && now.numerator === old.numerator && now.denominator === old.denominator));
    if (lost) throw new Error(`the answer no longer lists the split of ${isoDay(lost.t)} (${lost.ratio}) that the cache file holds; delete the file to accept that`);
  }
  return file;
}

/**
 * What is wrong with the split events of a cache: files without a list, and lists that are all empty. `counts` holds
 * the number of events of each symbol whose file has a list; `without` the symbols whose file has none.
 */
export function splitProblems(stocks: readonly string[], counts: Readonly<Record<string, number>>, without: readonly string[]): string[] {
  const problems: string[] = [];
  if (without.length > 0) problems.push(`No split events in the cache file of ${without.join(", ")}: download again without --offline.`);
  // Hundreds of stocks over decades always hold splits. Lists that are all empty mean Yahoo's answers stopped carrying
  // the events. A file without a list, or no file at all, says nothing about the answers and is reported on its own.
  const listed = stocks.filter((symbol) => counts[symbol] !== undefined);
  if (listed.length >= 50 && listed.every((symbol) => counts[symbol] === 0)) problems.push("Yahoo listed no split for any stock: the events are missing from its answers.");
  return problems;
}

/** The symbol Yahoo says a chart belongs to, upper-cased, or null when the answer does not name one. */
export function answeredSymbol(chart: RawChart): string | null {
  const symbol = chart.meta?.symbol;
  return typeof symbol === "string" && symbol.trim() ? symbol.trim().toUpperCase() : null;
}

function newClient() {
  return new YahooFinance({
    suppressNotices: ["yahooSurvey", "ripHistorical"],
    versionCheck: false,
    queue: { concurrency: 3 },
    validation: { logErrors: false, logOptionsErrors: false },
  });
}

type Client = ReturnType<typeof newClient>;

async function downloadOne(yf: Client, symbol: string, from: string, dir: string): Promise<number> {
  let lastError: unknown = null;
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt > 0) await new Promise((resolve) => setTimeout(resolve, 2_000 * 3 ** (attempt - 1)));
    try {
      const fetchedAt = new Date().toISOString();
      const chart = (await yf.chart(symbol, { period1: new Date(`${from}T00:00:00Z`), interval: "1d" }, { validateResult: false })) as unknown as RawChart;
      const file = cacheFileOf(symbol, from, fetchedAt, chart, readCache(dir, symbol));
      writeFileSync(cachePath(dir, symbol), JSON.stringify(file));
      return file.bars.length;
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError;
}

/** Downloads the symbols that have no fresh cache file, three at a time. Returns the symbols that failed. */
async function download(yf: Client, jobs: ReadonlyArray<{ symbol: string; from: string }>, dir: string, force: boolean): Promise<string[]> {
  const queue = jobs.filter(({ symbol, from }) => force || needsDownload(readCache(dir, symbol), from, Date.now()));
  console.log(`${jobs.length - queue.length} symbols are fresh in the cache, downloading ${queue.length}.`);
  const failed: string[] = [];
  let done = 0;
  const worker = async () => {
    for (let job = queue.shift(); job !== undefined; job = queue.shift()) {
      try {
        await downloadOne(yf, job.symbol, job.from, dir);
      } catch (error) {
        failed.push(job.symbol);
        console.error(`\n${job.symbol}: ${String(error).slice(0, 200)}`);
      }
      if (++done % 50 === 0) process.stdout.write(`${done} `);
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  process.stdout.write("\n");
  return failed.sort();
}

/** UTC midnight of the New York date of an instant. */
function newYorkDate(ms: number): number {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(ms));
  const part = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  return Date.UTC(part("year"), part("month") - 1, part("day"));
}

/**
 * Compares each symbol's last close before the quote's session with the quote's previous close. Exported for tests:
 * `quotes` are Yahoo quote rows (symbol, regularMarketTime, regularMarketPreviousClose).
 */
export function compareWithQuotes(
  bars: Readonly<Record<string, readonly DailyBar[]>>,
  quotes: ReadonlyArray<Record<string, unknown>>,
): Manifest["quoteCheck"] {
  const bySymbol = new Map(quotes.filter((q) => typeof q.symbol === "string").map((q) => [String(q.symbol).toUpperCase(), q]));
  const result: Manifest["quoteCheck"] = { checked: 0, withoutQuote: [], mismatched: [] };
  for (const symbol of Object.keys(bars).sort()) {
    const quote = bySymbol.get(symbol);
    const time = quote?.regularMarketTime;
    const ms = time instanceof Date ? time.getTime() : typeof time === "number" ? (time < 1e12 ? time * 1000 : time) : null;
    const previousClose = quote?.regularMarketPreviousClose;
    if (!quote || ms === null || typeof previousClose !== "number" || !(previousClose > 0)) {
      result.withoutQuote.push(symbol);
      continue;
    }
    const session = newYorkDate(ms);
    const before = bars[symbol].filter((bar) => bar.t < session).at(-1);
    result.checked++;
    if (!before || Math.abs(before.c / previousClose - 1) > QUOTE_TOLERANCE) result.mismatched.push({ symbol, bar: before?.c ?? NaN, quote: previousClose });
  }
  return result;
}

function arg(name: string, fallback: string): string {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

async function main() {
  const universePath = arg("universe", "research/universe/sp500.json");
  const dir = arg("cache", RESEARCH_CACHE_DIR);
  const from = arg("from", "1998-01-01");
  const benchmarksFrom = arg("benchmarks-from", "1990-01-01");
  const force = process.argv.includes("--force");
  const offline = process.argv.includes("--offline");

  const universe = JSON.parse(readFileSync(universePath, "utf8")) as UniverseFile;
  const stocks = universe.constituents.map((row) => row.symbol);
  const jobs = [...stocks.map((symbol) => ({ symbol, from })), ...BENCHMARKS.map((symbol) => ({ symbol, from: benchmarksFrom }))];
  mkdirSync(dir, { recursive: true });
  const yf = newClient();

  const problems: string[] = [];
  if (!offline) {
    const failed = await download(yf, jobs, dir, force);
    if (failed.length > 0) problems.push(`Download failed for ${failed.join(", ")}.`);
  }

  // Completed bars per symbol: a bar still forming when it was downloaded is dropped, as in npm run evaluate.
  const bars: Record<string, DailyBar[]> = {};
  const splits: Record<string, number> = {};
  const withoutSplits: string[] = [];
  for (const { symbol } of jobs) {
    const file = readCache(dir, symbol);
    if (!file) continue;
    bars[symbol] = dropFormingBar(file.bars, file.fetchedAt);
    if (Array.isArray(file.splits)) splits[symbol] = file.splits.length;
    else withoutSplits.push(symbol);
  }
  const missing = jobs.map((job) => job.symbol).filter((symbol) => !bars[symbol]);
  if (missing.length > 0) problems.push(`No cache file for ${missing.join(", ")}.`);
  problems.push(...splitProblems(stocks, splits, withoutSplits));

  const lastSession = bars.SPY?.at(-1)?.t ?? null;
  const stale = Object.keys(bars).filter((symbol) => bars[symbol].at(-1)?.t !== lastSession);
  if (stale.length > 0) problems.push(`Bars do not end on SPY's last session (${lastSession === null ? "none" : isoDay(lastSession)}) for ${stale.join(", ")}.`);

  let quoteCheck: Manifest["quoteCheck"] = { checked: 0, withoutQuote: [], mismatched: [] };
  if (!offline) {
    const symbols = Object.keys(bars).sort();
    const quotes: Array<Record<string, unknown>> = [];
    for (let i = 0; i < symbols.length; i += QUOTE_BATCH) {
      const batch = symbols.slice(i, i + QUOTE_BATCH);
      const rows = (await yf.quote(batch, { return: "array" }, { validateResult: false })) as unknown as Array<Record<string, unknown>>;
      quotes.push(...(rows ?? []));
    }
    quoteCheck = compareWithQuotes(bars, quotes);
    if (quoteCheck.mismatched.length > 0) {
      problems.push(`The last close differs from the live quote's previous close for ${quoteCheck.mismatched.map((m) => `${m.symbol} (${m.bar} vs ${m.quote})`).join(", ")}.`);
    }
    if (quoteCheck.withoutQuote.length > symbols.length * 0.02) problems.push(`No live quote for ${quoteCheck.withoutQuote.join(", ")}.`);
  }

  const manifest: Manifest = {
    createdAt: new Date().toISOString(),
    from,
    benchmarksFrom,
    benchmarks: [...BENCHMARKS],
    lastSession: lastSession === null ? null : isoDay(lastSession),
    symbols: Object.keys(bars)
      .sort()
      .map((symbol) => ({
        symbol,
        bars: bars[symbol].length,
        first: bars[symbol][0] ? isoDay(bars[symbol][0].t) : null,
        last: bars[symbol].at(-1) ? isoDay(bars[symbol].at(-1)!.t) : null,
        splits: splits[symbol] ?? null,
      })),
    quoteCheck,
  };
  writeFileSync(join(dir, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);

  const total = manifest.symbols.reduce((sum, entry) => sum + entry.bars, 0);
  const splitTotal = manifest.symbols.reduce((sum, entry) => sum + (entry.splits ?? 0), 0);
  console.log(`${manifest.symbols.length} symbols, ${total} bars, ${splitTotal} split events, last session ${manifest.lastSession ?? "none"} (cache: ${dir}).`);
  console.log(`Quote check: ${quoteCheck.checked} compared, ${quoteCheck.mismatched.length} mismatched, ${quoteCheck.withoutQuote.length} without a quote.`);
  if (problems.length > 0) {
    for (const problem of problems) console.error(problem);
    process.exit(1);
  }
}

// Runs only as a script, so a test can import the checks.
if (/ml-bars\.[cm]?[jt]s$/.test(process.argv[1] ?? "")) {
  main().catch((error: unknown) => {
    console.error(error);
    process.exit(1);
  });
}
