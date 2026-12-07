import { describe, expect, it } from "vitest";

import type { Bar } from "@/types/api";

import { aggregateBars, effectivePeriod, MIN_PERIOD_CANDLES, periodDataRange, periodWindowStart } from "./chart-utils";

// Weekly-or-longer candles on the quote page's chart: which data each period loads, how months fold into quarters and
// years, and the window a view opens on.

const month = (y: number, m: number, o: number, h: number, l: number, c: number, v: number | null = 100): Bar => ({ t: Date.UTC(y, m, 1), o, h, l, c, v });

// 2024-12 .. 2025-07: the last month of Q4 2024, Q1 and Q2 2025 complete, the first month of Q3 2025.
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

  it("passes days, weeks and months through and leaves its input alone", () => {
    const copy = structuredClone(months);
    expect(aggregateBars(months, "month")).toBe(months);
    aggregateBars(months, "year");
    expect(months).toEqual(copy);
  });
});

describe("periodDataRange and effectivePeriod", () => {
  it("loads weekly bars for weeks and the monthly history for months, quarters and years", () => {
    expect(periodDataRange("1y", "day")).toBe("2y");
    expect(periodDataRange("1mo", "week")).toBe("5y");
    expect(periodDataRange("1y", "month")).toBe("max");
    expect(periodDataRange("6mo", "quarter")).toBe("max");
    expect(periodDataRange("max", "year")).toBe("max");
  });

  it("keeps intraday ranges on their own bars", () => {
    expect(effectivePeriod("1d", "month")).toBe("day");
    expect(periodDataRange("5d", "year")).toBe("5d");
    expect(effectivePeriod("ytd", "quarter")).toBe("quarter");
  });
});

describe("periodWindowStart", () => {
  // Ten years of monthly candles, 2016-01 .. 2025-12.
  const monthly = Array.from({ length: 120 }, (_, i) => Date.UTC(2016, i, 1));

  it("opens on the range's window when it holds enough candles", () => {
    expect(periodWindowStart("2y", monthly)).toBe(Date.UTC(2023, 11, 1));
    expect(periodWindowStart("5y", monthly)).toBe(Date.UTC(2020, 11, 1));
  });

  it("widens a short range to the latest candles and keeps a long enough one", () => {
    expect(periodWindowStart("1mo", monthly)).toBe(monthly[monthly.length - MIN_PERIOD_CANDLES]);
    // One year back from 2025-12 is 2024-12: thirteen candles, already enough.
    expect(periodWindowStart("1y", monthly)).toBe(Date.UTC(2024, 11, 1));
  });

  it("shows everything for MAX or when there are few candles", () => {
    expect(periodWindowStart("max", monthly)).toBeNull();
    expect(periodWindowStart("1y", monthly.slice(-5))).toBeNull();
    expect(periodWindowStart("1y", [])).toBeNull();
  });
});
