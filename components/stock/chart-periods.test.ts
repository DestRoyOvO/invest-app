import { describe, expect, it } from "vitest";

import type { Bar } from "@/types/api";

import { aggregateBars, dataRange, historyRangeFor, MODES, PERIOD_WINDOW, PERIODS, periodRange, periodWindowStart, stepPeriod } from "./chart-utils";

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
  // Ten years of monthly candles, 2016-01 to 2025-12.
  const monthly = Array.from({ length: 120 }, (_, i) => Date.UTC(2016, i, 1));

  it("opens on the latest candles of a long history", () => {
    const longer = [Date.UTC(2015, 10, 1), Date.UTC(2015, 11, 1), ...monthly];
    expect(PERIOD_WINDOW).toBe(120);
    expect(periodWindowStart(longer)).toBe(Date.UTC(2016, 0, 1));
    expect(longer.filter((t) => t >= Date.UTC(2016, 0, 1))).toHaveLength(PERIOD_WINDOW);
  });

  it("shows every candle of a history no longer than the window", () => {
    expect(periodWindowStart(monthly)).toBeNull();
    expect(periodWindowStart(monthly.slice(-5))).toBeNull();
    expect(periodWindowStart([])).toBeNull();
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
