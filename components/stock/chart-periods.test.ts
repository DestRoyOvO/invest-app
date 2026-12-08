import { describe, expect, it } from "vitest";

import type { Bar } from "@/types/api";

import { aggregateBars, dataRange, historyRangeFor, MODES, PERIOD_WINDOW, PERIODS, periodRange, periodWindowStart, RIGHT_GAP, stepPeriod } from "./chart-utils";

// The period mode of the quote page's chart (日K, 周K, 月K, 季K, 年K): which bars carry each period, how months fold
// into quarters and years, the candles a view opens on and the [ and ] keys.

const month = (y: number, m: number, o: number, h: number, l: number, c: number, v: number | null = 100): Bar => ({ t: Date.UTC(y, m, 1), o, h, l, c, v });

// 2024-12 to 2025-07: the last month of Q4 2024, Q1 and Q2 2025 complete, the first month of Q3 2025.
const months: Bar[] = [
  month(2024, 11, 10, 12, 9, 11),
  month(2025, 0, 11, 13, 10, 12),
  month(2025, 1, 12, 15, 11, 14),
  month(2025, 2, 14, 14.5, 8, 9),
  month(2025, 3, 9, 10, 7, 8, null),
  month(2025, 4, 8, 11, 8, 10, 50),
  month(2025, 5, 10, 12, 9, 11, 50),
  month(2025, 6, 11, 16, 11, 15),
];

describe("aggregateBars", () => {
  it("folds months into quarters: first open, last close, extreme high and low, summed volume", () => {
    expect(aggregateBars(months, "quarter")).toEqual([
      { t: Date.UTC(2024, 11, 1), o: 10, h: 12, l: 9, c: 11, v: 100 },
      { t: Date.UTC(2025, 0, 1), o: 11, h: 15, l: 8, c: 9, v: 300 },
      { t: Date.UTC(2025, 3, 1), o: 9, h: 12, l: 7, c: 11, v: 100 },
      { t: Date.UTC(2025, 6, 1), o: 11, h: 16, l: 11, c: 15, v: 100 },
    ]);
  });

  it("folds months into calendar years", () => {
    expect(aggregateBars(months, "year")).toEqual([
      { t: Date.UTC(2024, 11, 1), o: 10, h: 12, l: 9, c: 11, v: 100 },
      { t: Date.UTC(2025, 0, 1), o: 11, h: 16, l: 7, c: 15, v: 500 },
    ]);
  });

  it("keeps a null volume when no month in the period has one", () => {
    expect(aggregateBars([month(2025, 3, 9, 10, 7, 8, null)], "quarter")[0].v).toBeNull();
  });

  it("passes days, weeks, months and the range mode's bars through, and leaves its input alone", () => {
    const copy = structuredClone(months);
    for (const period of ["day", "week", "month", null] as const) expect(aggregateBars(months, period)).toBe(months);
    aggregateBars(months, "year");
    expect(months).toEqual(copy);
  });
});

describe("periodRange", () => {
  it("loads two years of days, five years of weeks and the monthly history for months, quarters and years", () => {
    expect(PERIODS.map(periodRange)).toEqual(["2y", "5y", "max", "max", "max"]);
  });

  it("names ranges that load their own bars, so a period never shows another range's window", () => {
    for (const period of PERIODS) expect(dataRange(periodRange(period))).toBe(periodRange(period));
  });

  it("compares days and weeks on dividend-adjusted closes and longer periods on the bars themselves", () => {
    expect(PERIODS.map((period) => historyRangeFor(periodRange(period)))).toEqual(["2y", "5y", null, null, null]);
  });
});

describe("periodWindowStart", () => {
  // Ten years of monthly candles, 2017-01 to 2026-12.
  const monthly = Array.from({ length: 120 }, (_, i) => Date.UTC(2017, i, 1));
  const days = (count: number) => Array.from({ length: count }, (_, i) => Date.UTC(2025, 0, 1 + i));

  it("opens each period on a number of candles that reads on a screen", () => {
    expect(PERIOD_WINDOW).toEqual({ day: 80, week: 80, month: 60, quarter: 40, year: 60 });
    expect(RIGHT_GAP).toBe(3);
  });

  it("opens on the latest candles of a long history", () => {
    // Five years of months: 2022-01 is the first of the latest 60.
    expect(periodWindowStart(monthly, "month")).toBe(Date.UTC(2022, 0, 1));
    expect(monthly.filter((t) => t >= Date.UTC(2022, 0, 1))).toHaveLength(PERIOD_WINDOW.month);
    for (const period of PERIODS) {
      const times = days(PERIOD_WINDOW[period] + 7);
      expect(periodWindowStart(times, period)).toBe(times[7]);
    }
  });

  it("shows every candle of a history no longer than the window", () => {
    expect(periodWindowStart(monthly.slice(-60), "month")).toBeNull();
    // The same ten years as forty quarters and as ten years.
    expect(periodWindowStart(monthly.filter((_, i) => i % 3 === 0), "quarter")).toBeNull();
    expect(periodWindowStart(monthly.filter((_, i) => i % 12 === 0), "year")).toBeNull();
    expect(periodWindowStart([], "day")).toBeNull();
  });
});

describe("stepPeriod", () => {
  it("steps through the periods and stops at the ends", () => {
    expect(stepPeriod("day", 1)).toBe("week");
    expect(stepPeriod("quarter", 1)).toBe("year");
    expect(stepPeriod("year", 1)).toBe("year");
    expect(stepPeriod("month", -1)).toBe("week");
    expect(stepPeriod("day", -1)).toBe("day");
  });
});

describe("the two modes", () => {
  it("lists the ranges first, the mode a fresh browser opens in", () => {
    expect(MODES).toEqual(["range", "period"]);
  });
});
