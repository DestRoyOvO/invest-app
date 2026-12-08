// Pure helpers behind the price chart workstation (PriceChart.tsx), kept free of React and of lightweight-charts so
// they can be tested: which data a range loads, the visible window, studies, time zones and axis labels.

import { tpl } from "@/lib/format";
import type { Bar, ChartRange, HistoryRange } from "@/types/api";

export const RANGES: readonly ChartRange[] = ["1d", "5d", "1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y", "max"];

export const MAX_COMPARE = 3;

/**
 * The chart range whose bars a view loads. Every daily view up to two years shares one two-year request: switching
 * between 1M and 1Y needs no new data, the moving averages have their warm-up bars, and panning left shows more.
 */
export function dataRange(range: ChartRange): ChartRange {
  switch (range) {
    case "1mo":
    case "3mo":
    case "6mo":
    case "ytd":
    case "1y":
    case "2y":
      return "2y";
    default:
      return range;
  }
}

/** True when comparisons use dividend-adjusted closes from /api/history (6 months and longer, up to five years). */
export function historyRangeFor(range: ChartRange): HistoryRange | null {
  if (range === "6mo" || range === "ytd" || range === "1y" || range === "2y") return "2y";
  if (range === "5y") return "5y";
  return null;
}

/** Start of the visible window for a view over shared data (UTC ms), or null to show all of it. */
export function windowStart(range: ChartRange, lastT: number): number | null {
  const d = new Date(lastT);
  const y = d.getUTCFullYear();
  const m = d.getUTCMonth();
  const day = d.getUTCDate();
  switch (range) {
    case "1mo":
      return Date.UTC(y, m - 1, day);
    case "3mo":
      return Date.UTC(y, m - 3, day);
    case "6mo":
      return Date.UTC(y, m - 6, day);
    case "ytd":
      return Date.UTC(y, 0, 1);
    case "1y":
      return Date.UTC(y - 1, m, day);
    default:
      return null;
  }
}

/**
 * How the toolbar picks a view. "range" picks a span of time (1D to MAX), and the span decides what a bar is: 5 or 15
 * minutes, a day, a week or a month. "period" picks what one candle stands for, as Chinese market apps do (日K, 周K,
 * 月K, 季K, 年K), and panning and zooming pick the span.
 */
export type ChartMode = "range" | "period";

export const MODES: readonly ChartMode[] = ["range", "period"];

/** What one candle of the period mode stands for: a session (day) or a calendar week, month, quarter or year. */
export type ChartPeriod = "day" | "week" | "month" | "quarter" | "year";

export const PERIODS: readonly ChartPeriod[] = ["day", "week", "month", "quarter", "year"];

/**
 * Candles a period view opens on, the latest ones; the earlier ones are a pan or a zoom away. Few enough that every
 * candle is wide enough to read, over a span short enough that its prices do not press the older candles flat under
 * the latest ones: about four months of days, a year and a half of weeks, five years of months, ten years of quarters,
 * and as good as every year (sixty).
 */
export const PERIOD_WINDOW: Readonly<Record<ChartPeriod, number>> = { day: 80, week: 80, month: 60, quarter: 40, year: 60 };

/** Bar widths the chart keeps empty right of the latest bar, where the labels of the investor's price lines sit. */
export const RIGHT_GAP = 3;

/**
 * The chart range whose bars carry a period: two years of daily bars, five years of weekly bars, and the whole monthly
 * history for months, quarters and years (the last two are folded from it by aggregateBars).
 */
export function periodRange(period: ChartPeriod): ChartRange {
  return period === "day" ? "2y" : period === "week" ? "5y" : "max";
}

/** Calendar bucket of a bar time (UTC ms) for quarters and years. */
function bucketOf(t: number, period: "quarter" | "year"): number {
  const d = new Date(t);
  return period === "year" ? d.getUTCFullYear() : d.getUTCFullYear() * 4 + Math.floor(d.getUTCMonth() / 3);
}

/**
 * Monthly bars folded into quarterly or yearly candles: the first month's open, the last month's close, the highest
 * high, the lowest low and the summed volume (null when no month carries one). Each candle sits at its first month's
 * time. Days, weeks and months come from Yahoo as they are and pass through unchanged, as do the bars of the range
 * mode (null).
 */
export function aggregateBars(bars: readonly Bar[], period: ChartPeriod | null): Bar[] {
  if (period !== "quarter" && period !== "year") return bars as Bar[];
  const out: Bar[] = [];
  let key: number | null = null;
  for (const bar of bars) {
    const k = bucketOf(bar.t, period);
    const last = out.at(-1);
    if (last && k === key) {
      last.h = Math.max(last.h, bar.h);
      last.l = Math.min(last.l, bar.l);
      last.c = bar.c;
      if (bar.v !== null) last.v = (last.v ?? 0) + bar.v;
    } else {
      key = k;
      out.push({ t: bar.t, o: bar.o, h: bar.h, l: bar.l, c: bar.c, v: bar.v });
    }
  }
  return out;
}

/**
 * Start of the window a period view opens on: the time of the first of its latest PERIOD_WINDOW candles, or null to
 * show them all. `barTimes` are the candles' times in ascending order, and the answer is one of them. The window ends
 * RIGHT_GAP bar widths after the last candle, as a chart fitted to all its bars does.
 */
export function periodWindowStart(barTimes: readonly number[], period: ChartPeriod): number | null {
  const size = PERIOD_WINDOW[period];
  return barTimes.length > size ? barTimes[barTimes.length - size] : null;
}

/** The period before or after `period` in PERIODS (the [ and ] keys of the period mode), clamped at the ends. */
export function stepPeriod(period: ChartPeriod, step: -1 | 1): ChartPeriod {
  const index = PERIODS.indexOf(period);
  return PERIODS[Math.min(Math.max(index + step, 0), PERIODS.length - 1)];
}

/** The range before or after `range` in RANGES (the [ and ] keys), clamped at the ends. */
export function stepRange(range: ChartRange, step: -1 | 1): ChartRange {
  const index = RANGES.indexOf(range);
  return RANGES[Math.min(Math.max(index + step, 0), RANGES.length - 1)];
}

export interface SeriesSlot {
  /** Series token number: --series-1 ... --series-4. */
  token: 1 | 2 | 3 | 4;
  dashed: boolean;
}

/**
 * Colors of the three comparison lines. Normally series 1 to 3, with series 2 dashed because series 1 and 2 look
 * alike to red-green color-blind readers. The color-blind price convention turns --series-1 into --fg, the color of
 * the quote's own line, so there the comparisons take series 2 to 4.
 */
export function compareSlots(colorBlindConvention: boolean): SeriesSlot[] {
  return colorBlindConvention
    ? [
        { token: 2, dashed: false },
        { token: 3, dashed: false },
        { token: 4, dashed: false },
      ]
    : [
        { token: 1, dashed: false },
        { token: 2, dashed: true },
        { token: 3, dashed: false },
      ];
}

/**
 * True when two intraday series share at least one bar start, that is, trade at the same time at least once. Sessions
 * on different exchanges can be disjoint (Hong Kong closes before New York opens), and a percentage comparison of
 * two sessions that never overlap draws two unrelated lines side by side.
 */
export function sharesSession(mainTimes: readonly number[], otherTimes: readonly number[]): boolean {
  const main = new Set(mainTimes);
  return otherTimes.some((time) => main.has(time));
}

/** The price scale stretches to an investor level (average cost, target, stop) within this share of the visible span. */
export const LEVEL_REACH = 0.25;

export interface PriceLevel<K extends string> {
  key: K;
  price: number | null | undefined;
}

/**
 * Levels the chart leaves off screen because they sit beyond LEVEL_REACH of the visible price span (the autoscale
 * keeps the candles readable instead), with the side they are on, so the legend can still name them.
 */
export function offscreenLevels<K extends string>(
  levels: readonly PriceLevel<K>[],
  low: number | null,
  high: number | null,
): Array<{ key: K; price: number; side: "below" | "above" }> {
  if (low === null || high === null || !Number.isFinite(low) || !Number.isFinite(high) || high < low) return [];
  const reach = (high - low) * LEVEL_REACH;
  const out: Array<{ key: K; price: number; side: "below" | "above" }> = [];
  for (const { key, price } of levels) {
    if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) continue;
    if (price < low - reach) out.push({ key, price, side: "below" });
    else if (price > high + reach) out.push({ key, price, side: "above" });
  }
  return out;
}

/**
 * Levels the chart draws as lines: those within LEVEL_REACH of the visible price span, which the autoscale stretches
 * to (every other set level is in offscreenLevels), in the order given. None without prices in view.
 */
export function drawnLevels<K extends string>(levels: readonly PriceLevel<K>[], low: number | null, high: number | null): Array<{ key: K; price: number }> {
  if (low === null || high === null || !Number.isFinite(low) || !Number.isFinite(high) || high < low) return [];
  const reach = (high - low) * LEVEL_REACH;
  const out: Array<{ key: K; price: number }> = [];
  for (const { key, price } of levels) {
    if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) continue;
    if (price >= low - reach && price <= high + reach) out.push({ key, price });
  }
  return out;
}

export interface LevelLineWords<K extends string> {
  /** The sentence around the list: "Lines on the chart: {levels}". */
  sentence: string;
  /** One level: "{label} {price}". */
  item: string;
  /** Between two levels: ", ". */
  separator: string;
  /** Each level's name, as its price line is titled on the chart: "Target". */
  labels: Readonly<Record<K, string>>;
}

/**
 * The sentence that tells a screen reader which of the investor's lines the chart draws, with their prices ("Lines on
 * the chart: Target 340.00, Stop 260.00"): the canvas is hidden from assistive technology, and the legend names only
 * the levels beyond reach. It follows the prices in view (the range and any pan or zoom set `low` and `high`). Null
 * when no line is drawn: no level set, every level off the chart, no prices in view, or a comparison, which draws no
 * price lines.
 */
export function levelLinesText<K extends string>(
  levels: readonly PriceLevel<K>[],
  low: number | null,
  high: number | null,
  compare: boolean,
  words: LevelLineWords<K>,
  formatPrice: (price: number) => string,
): string | null {
  if (compare) return null;
  const drawn = drawnLevels(levels, low, high);
  if (drawn.length === 0) return null;
  const items = drawn.map(({ key, price }) => tpl(words.item, { label: words.labels[key], price: formatPrice(price) }));
  return tpl(words.sentence, { levels: items.join(words.separator) });
}

/** Hides pre- and post-market bars unless extended hours are on; daily bars have no session and always stay. */
export function visibleBars(bars: readonly Bar[], extended: boolean): Bar[] {
  return extended ? [...bars] : bars.filter((bar) => (bar.session ?? "regular") === "regular");
}

/** Volume older than this before the latest bar says nothing about how the symbol trades now. */
const VOLUME_RECENCY_MS = 365 * 86_400_000;

/**
 * True when the bars carry volume: some bar within a year of the latest one has a positive volume. Yahoo sends only
 * nulls and zeros for instruments without exchange volume (yields such as ^TNX, other indices without volume, currency
 * pairs such as EURUSD=X) in every range; ^TNX's MAX chart adds five months of volume from 2005, which tell nothing
 * about it now. Crypto pairs report volume on some intraday bars only (BTC-USD: 80 of 288 five-minute bars on
 * 2026-11-08), which counts.
 */
export function carriesVolume(bars: ReadonlyArray<Pick<Bar, "t" | "v">>): boolean {
  const last = bars.at(-1);
  if (!last) return false;
  const from = last.t - VOLUME_RECENCY_MS;
  return bars.some((bar) => bar.v !== null && bar.v > 0 && bar.t >= from);
}

// ---------------------------------------------------------------------------
// Studies
// ---------------------------------------------------------------------------

/** Simple moving average aligned with the input: null until `period` values are available. */
export function smaSeries(values: readonly number[], period: number): Array<number | null> {
  const out = new Array<number | null>(values.length).fill(null);
  if (period < 1) return out;
  let sum = 0;
  for (let i = 0; i < values.length; i++) {
    sum += values[i];
    if (i >= period) sum -= values[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

/** Bollinger bands: the moving average plus and minus `k` population standard deviations over `period` values. */
export function bollingerSeries(values: readonly number[], period = 20, k = 2): { upper: Array<number | null>; lower: Array<number | null> } {
  const upper = new Array<number | null>(values.length).fill(null);
  const lower = new Array<number | null>(values.length).fill(null);
  for (let i = period - 1; i < values.length; i++) {
    let sum = 0;
    for (let j = i - period + 1; j <= i; j++) sum += values[j];
    const mean = sum / period;
    let squares = 0;
    for (let j = i - period + 1; j <= i; j++) squares += (values[j] - mean) ** 2;
    const sd = Math.sqrt(squares / period);
    upper[i] = mean + k * sd;
    lower[i] = mean - k * sd;
  }
  return { upper, lower };
}

/**
 * A band as the points of its line: a value where the band is a price, a gap (a time alone) where it falls to zero or
 * below, and nothing before its first value. On yearly candles of a stock that multiplied, two standard deviations
 * under the 20-year mean are below zero: a price scale stretched down to that would press the candles flat, and a log
 * scale has no place for it.
 */
export function bandPoints(times: readonly number[], values: ReadonlyArray<number | null>): Array<{ time: number; value?: number }> {
  const out: Array<{ time: number; value?: number }> = [];
  values.forEach((value, i) => {
    if (value === null || !Number.isFinite(value)) return;
    out.push(value > 0 ? { time: times[i], value } : { time: times[i] });
  });
  return out;
}

/** Percent change from `first` to `last` (percent units), or null when either is missing or the base is not positive. */
export function percentChange(first: number | null | undefined, last: number | null | undefined): number | null {
  if (typeof first !== "number" || typeof last !== "number" || !Number.isFinite(first) || !Number.isFinite(last) || first <= 0) return null;
  return (last / first - 1) * 100;
}

// ---------------------------------------------------------------------------
// Time
// ---------------------------------------------------------------------------

const offsetFormatters = new Map<string, Intl.DateTimeFormat>();

/** UTC offset of `timeZone` at the instant `ms`, in seconds (e.g. -18000 for New York in winter). 0 if unknown. */
export function zoneOffsetSeconds(ms: number, timeZone: string | null): number {
  if (!timeZone) return 0;
  let formatter = offsetFormatters.get(timeZone);
  if (!formatter) {
    try {
      formatter = new Intl.DateTimeFormat("en-US", {
        timeZone,
        hourCycle: "h23",
        year: "numeric",
        month: "numeric",
        day: "numeric",
        hour: "numeric",
        minute: "numeric",
        second: "numeric",
      });
    } catch {
      return 0;
    }
    offsetFormatters.set(timeZone, formatter);
  }
  const parts: Record<string, number> = {};
  for (const part of formatter.formatToParts(new Date(ms))) if (part.type !== "literal") parts[part.type] = Number(part.value);
  const asUtc = Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second);
  return Math.round((asUtc - Math.floor(ms / 1000) * 1000) / 1000);
}

/**
 * Chart time (seconds) for a bar. The chart draws times as UTC, so intraday bars are shifted by the exchange's offset
 * at that instant and read as local exchange time; daily bars are already UTC midnight of their session date.
 */
export function chartTime(t: number, intraday: boolean, timeZone: string | null): number {
  const seconds = Math.floor(t / 1000);
  return intraday ? seconds + zoneOffsetSeconds(t, timeZone) : seconds;
}

/**
 * The close each intraday bar's change is measured from: the last regular-session close of an earlier session date
 * (the first session in the data uses `previousClose`). A date with only pre-market bars so far keeps the previous
 * session's close, so Monday's pre-market compares with Friday's close.
 */
export function sessionBaselines(bars: readonly Bar[], previousClose: number | null, timeZone: string | null): Array<number | null> {
  const out: Array<number | null> = [];
  let currentDay: number | null = null;
  let baseline = previousClose;
  let lastRegular: number | null = null;
  for (const bar of bars) {
    const day = Math.floor((bar.t / 1000 + zoneOffsetSeconds(bar.t, timeZone)) / 86_400);
    if (currentDay !== null && day !== currentDay && lastRegular !== null) {
      baseline = lastRegular;
      lastRegular = null;
    }
    currentDay = day;
    out.push(baseline);
    if ((bar.session ?? "regular") === "regular") lastRegular = bar.c;
  }
  return out;
}

/**
 * Index of the last bar time at or before `t` (both in the same units), so an event marker lands on the bar that
 * contains it (a dividend on a weekly or monthly bar, an earnings date on a holiday). -1 when `t` precedes every bar.
 */
export function barIndexAt(times: readonly number[], t: number): number {
  let lo = 0;
  let hi = times.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

export type ChartEventKind = "dividend" | "split" | "earnings";

/** A dividend, a split or an earnings report, on the candle that contains it. */
export interface ChartEventMark {
  /** The candle's time. */
  time: number;
  kind: ChartEventKind;
  /** A dividend's amount per share. */
  amount?: number;
  /** A split's ratio, such as "4:1". */
  ratio?: string;
}

/** One entry of the legend about a candle's events. */
export type EventSummary = { kind: "dividend"; amount: number; count: number } | { kind: "split"; ratio: string } | { kind: "earnings" };

/**
 * What the legend says about the events of one candle: its dividends once, as their sum and their number (a yearly
 * candle holds four, a monthly one now and then a special dividend beside the regular one), then each split with its
 * ratio, then its earnings reports once.
 */
export function summarizeEvents(marks: readonly ChartEventMark[]): EventSummary[] {
  const out: EventSummary[] = [];
  const dividends = marks.filter((mark) => mark.kind === "dividend");
  if (dividends.length > 0) out.push({ kind: "dividend", amount: dividends.reduce((sum, mark) => sum + (mark.amount ?? 0), 0), count: dividends.length });
  for (const mark of marks) if (mark.kind === "split") out.push({ kind: "split", ratio: mark.ratio ?? "" });
  if (marks.some((mark) => mark.kind === "earnings")) out.push({ kind: "earnings" });
  return out;
}

// ---------------------------------------------------------------------------
// Axis labels
// ---------------------------------------------------------------------------

/**
 * Decimals for a set of price ticks: none when every tick is whole (250, not 250.00), otherwise the fewest that
 * show the step between ticks (182.5) and at most four for sub-dollar prices.
 */
export function tickDecimals(ticks: readonly number[]): number {
  const finite = ticks.filter(Number.isFinite);
  if (finite.length === 0) return 2;
  for (let digits = 0; digits <= 4; digits++) {
    const factor = 10 ** digits;
    if (finite.every((tick) => Math.abs(Math.round(tick * factor) - tick * factor) < 1e-6 * Math.max(1, Math.abs(tick * factor)))) return digits;
  }
  return 4;
}

/**
 * Decimals for each tick of a price axis. Ticks share one count (the fewest that show the step, at most `precision`)
 * unless they span more than a factor of 50, as a log scale over decades does: then each tick gets its own
 * (600, 60, 6, 0.6, 0.06), at most four.
 */
export function tickDigits(ticks: readonly number[], precision: number): number[] {
  const positive = ticks.filter((tick) => Number.isFinite(tick) && tick > 0);
  const spread = positive.length > 1 ? Math.max(...positive) / Math.min(...positive) : 1;
  if (spread > 50) return ticks.map((tick) => Math.min(tickDecimals([tick]), 4));
  const shared = Math.min(tickDecimals(ticks), precision);
  return ticks.map(() => shared);
}
