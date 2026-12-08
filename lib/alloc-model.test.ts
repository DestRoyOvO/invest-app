import { describe, expect, it } from "vitest";

import {
  ALLOC_RULES,
  ALLOC_SLEEVES,
  ALLOC_SYMBOLS,
  carryForward,
  CASH_SYMBOL,
  completedMonthEnds,
  currentTarget,
  missingSymbols,
  PAPER_START,
  paperRecord,
  targetAt,
  type Closes,
} from "./alloc-model";

const DAY = 86_400_000;

/** Weekday sessions from `start` (UTC). */
function sessions(start: string, count: number): number[] {
  const out: number[] = [];
  let t = Date.parse(`${start}T00:00:00Z`);
  while (out.length < count) {
    const d = new Date(t).getUTCDay();
    if (d !== 0 && d !== 6) out.push(t);
    t += DAY;
  }
  return out;
}

/** A price path with a steady drift and an alternating wiggle of the given size, so volatility is known and nonzero. */
function path(n: number, drift: number, wiggle: number): number[] {
  const out = [100];
  for (let i = 1; i < n; i++) out.push(out[i - 1] * (1 + drift + (i % 2 === 0 ? wiggle : -wiggle)));
  return out;
}

function market(n: number, drifts: Partial<Record<string, number>>, wiggles: Partial<Record<string, number>> = {}): { dates: number[]; closes: Closes } {
  const dates = sessions("2024-01-01", n);
  const closes: Closes = {};
  for (const { symbol } of ALLOC_SLEEVES) closes[symbol] = path(n, drifts[symbol] ?? -0.001, wiggles[symbol] ?? 0.01);
  closes[CASH_SYMBOL] = path(n, 0.0001, 0);
  return { dates, closes };
}

/** A seeded market: every fund a random walk with its own drift and volatility, so votes and weights change by month. */
function noisyMarket(n: number): { dates: number[]; closes: Closes } {
  let seed = 20261207;
  const uniform = () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };
  const dates = sessions("2024-01-01", n);
  const closes: Record<string, number[]> = {};
  ALLOC_SLEEVES.forEach(({ symbol }, k) => {
    const series = [100];
    for (let i = 1; i < n; i++) series.push(series[i - 1] * (1 + 0.0004 * ((k % 3) - 1) + (0.02 + 0.004 * k) * (uniform() * 2 - 1)));
    closes[symbol] = series;
  });
  closes[CASH_SYMBOL] = path(n, 0.00015, 0);
  return { dates, closes };
}

describe("the frozen rules", () => {
  // The paper record is only a test of the rule if the rule does not move. Changing any value below needs a new
  // PAPER_START (docs/alloc-model.md), and then this test changes with it.
  it("are the ones pinned on 2026-12-07", () => {
    expect(PAPER_START).toBe("2026-12-07");
    expect(ALLOC_RULES).toEqual({ lookbacks: [21, 63, 126, 252], volWindow: 63, targetVolatility: 0.1, costPerSide: 0.001, benchmark: { SPY: 0.6, IEF: 0.4 } });
    expect(ALLOC_SLEEVES.map((s) => s.symbol)).toEqual(["SPY", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "LQD", "GLD", "DBC"]);
    expect(CASH_SYMBOL).toBe("BIL");
  });
});

describe("completedMonthEnds", () => {
  it("lists the last session of each month that has ended", () => {
    const dates = sessions("2026-10-26", 30);
    const ends = completedMonthEnds(dates).map((i) => new Date(dates[i]).toISOString().slice(0, 10));
    expect(ends).toEqual(["2026-10-30", "2026-11-30"]);
  });
});

describe("targetAt", () => {
  it("holds only sleeves that beat cash, by 1 / volatility, scaled to the volatility target", () => {
    const { dates, closes } = market(300, { SPY: 0.002, TLT: 0.002 }, { SPY: 0.02, TLT: 0.01 });
    const t = targetAt(dates, closes, 299)!;
    expect(Object.keys(t.weights).sort()).toEqual(["SPY", "TLT"]);
    expect(t.votes.SPY).toBe(1);
    expect(t.votes.EFA).toBe(0);
    // TLT is half as volatile as SPY, so it gets twice the weight.
    expect(t.weights.TLT / t.weights.SPY).toBeCloseTo(2, 1);
    expect(t.cash).toBeCloseTo(1 - t.weights.TLT - t.weights.SPY);
    expect(t.cash).toBeGreaterThanOrEqual(0);
  });

  it("never holds more than 100%", () => {
    const drifts = Object.fromEntries(ALLOC_SLEEVES.map((s) => [s.symbol, 0.002]));
    const { dates, closes } = market(300, drifts, Object.fromEntries(ALLOC_SLEEVES.map((s) => [s.symbol, 0.0005])));
    const t = targetAt(dates, closes, 299)!;
    const risky = Object.values(t.weights).reduce((s, w) => s + w, 0);
    expect(risky).toBeCloseTo(1, 6);
    expect(t.cash).toBeCloseTo(0, 6);
  });

  it("is all cash when nothing beats cash, and null without a year of history", () => {
    const { dates, closes } = market(300, {});
    expect(targetAt(dates, closes, 299)?.cash).toBe(1);
    expect(targetAt(dates, closes, Math.max(...ALLOC_RULES.lookbacks) - 1)).toBeNull();
  });

  it("reads no price after its session", () => {
    const { dates, closes } = market(320, { SPY: 0.002 });
    const cut: Closes = Object.fromEntries(Object.entries(closes).map(([k, v]) => [k, v.slice(0, 301)]));
    expect(targetAt(dates, closes, 300)).toEqual(targetAt(dates.slice(0, 301), cut, 300));
  });
});

describe("carryForward and missingSymbols", () => {
  it("fills a missing close with the one before it and leaves the start of a series empty", () => {
    expect(carryForward({ A: [null, 10, null, null, 12, 0], B: [] })).toEqual({ A: [null, 10, 10, 10, 12, 12], B: [] });
  });

  it("names the model's symbols that have no price at all", () => {
    const { closes } = market(10, {});
    expect(missingSymbols(closes)).toEqual([]);
    const partial: Closes = { ...closes, EEM: closes.EEM.map(() => null) };
    delete (partial as Record<string, unknown>)[CASH_SYMBOL];
    expect(missingSymbols(partial)).toEqual(["EEM", CASH_SYMBOL]);
    expect(missingSymbols({})).toEqual(ALLOC_SYMBOLS);
  });
});

describe("paperRecord and currentTarget", () => {
  it("forms the book at the close of the session after the first month end on or after the pin, with 60/40 beside it", () => {
    const { dates, closes } = market(600, { SPY: 0.001, IEF: 0.0003 });
    const start = new Date(dates[400]).toISOString().slice(0, 10);
    const record = paperRecord(dates, closes, start);
    const firstEnd = completedMonthEnds(dates).find((i) => dates[i] >= dates[400])!;
    expect(record.targets[0].index).toBe(firstEnd);
    expect(record.start).toBe(dates[firstEnd + 1]);
    expect(record.points[0].date).toBe(dates[firstEnd + 1]);
    expect(record.points).toHaveLength(dates.length - (firstEnd + 1));
    // On the day the book is formed it has only paid the cost of the first trades: 60/40 trades 100% of its value.
    expect(record.points[0].benchmark).toBeCloseTo(1 - ALLOC_RULES.costPerSide, 12);
    expect(record.points[0].model).toBeLessThanOrEqual(1);
    expect(record.points[0].model).toBeGreaterThan(1 - ALLOC_RULES.costPerSide - 1e-12);
    expect(record.points.at(-1)!.benchmark).toBeGreaterThan(1);
    expect(record.targets.every((t) => t.date >= dates[400])).toBe(true);
  });

  it("earns exactly the benchmark's return when given the benchmark's weights and no cost", () => {
    // 60/40 held from the first application with monthly rebalancing and no cost: two sessions later its value is
    // the weighted growth of SPY and IEF over those sessions.
    const { dates, closes } = market(600, { SPY: 0.001, IEF: 0.0003 }, { SPY: 0, IEF: 0 });
    const start = new Date(dates[400]).toISOString().slice(0, 10);
    const record = paperRecord(dates, closes, start, { ...ALLOC_RULES, costPerSide: 0 });
    const first = record.targets[0].index + 1;
    const grow = (symbol: string, k: number) => (closes[symbol][first + k] as number) / (closes[symbol][first] as number);
    expect(record.points[5].benchmark).toBeCloseTo(0.6 * grow("SPY", 5) + 0.4 * grow("IEF", 5), 12);
  });

  it("keeps the same book as an account counted in dollars: drift, monthly trades at a cost, cash in BIL", () => {
    // An independent account of the same rules: dollars held in each fund and in BIL, traded to the record's targets at
    // the close of the session after each month end, paying the cost on every dollar traded. The record must show the
    // same value on every session, for the model and for 60/40.
    const { dates, closes } = noisyMarket(700);
    const start = new Date(dates[400]).toISOString().slice(0, 10);
    const record = paperRecord(dates, closes, start);
    expect(record.targets.length).toBeGreaterThan(8);
    // The market moves enough to exercise the book: the holdings change, some months are fully invested and some hold cash.
    expect(new Set(record.targets.map((t) => Object.keys(t.weights).sort().join())).size).toBeGreaterThan(1);
    expect(record.targets.some((t) => t.cash > 0.1)).toBe(true);
    expect(record.targets.some((t) => t.cash < 1e-9)).toBe(true);

    const price = (symbol: string, i: number) => closes[symbol][i] as number;
    const account = (targets: ReadonlyArray<{ index: number; weights: Readonly<Record<string, number>> }>) => {
      const trades = new Map(targets.map((t) => [t.index + 1, t.weights]));
      const first = targets[0].index + 1;
      let held: Record<string, number> = {};
      let cash = 1;
      const values: number[] = [];
      for (let i = first; i < dates.length; i++) {
        if (i > first) {
          for (const symbol of Object.keys(held)) held[symbol] *= price(symbol, i) / price(symbol, i - 1);
          cash *= price(CASH_SYMBOL, i) / price(CASH_SYMBOL, i - 1);
        }
        let total = cash + Object.values(held).reduce((sum, v) => sum + v, 0);
        const weights = trades.get(i);
        if (weights) {
          let traded = 0;
          for (const symbol of new Set([...Object.keys(held), ...Object.keys(weights)])) traded += Math.abs((weights[symbol] ?? 0) * total - (held[symbol] ?? 0));
          total -= ALLOC_RULES.costPerSide * traded;
          held = Object.fromEntries(Object.entries(weights).map(([symbol, w]) => [symbol, w * total]));
          cash = total - Object.values(held).reduce((sum, v) => sum + v, 0);
        }
        values.push(total);
      }
      return values;
    };
    const model = account(record.targets);
    const benchmark = account(record.targets.map((t) => ({ index: t.index, weights: ALLOC_RULES.benchmark })));
    expect(record.points).toHaveLength(model.length);
    record.points.forEach((point, k) => {
      expect(point.model).toBeCloseTo(model[k], 10);
      expect(point.benchmark).toBeCloseTo(benchmark[k], 10);
    });
    // The targets it trades to are the rule's own at each month end.
    for (const target of record.targets) expect(target).toEqual(targetAt(dates, closes, target.index));
  });

  it("treats a session one fund has no bar for as a day without a move", () => {
    const { dates, closes } = market(600, { SPY: 0.001, IEF: 0.0003 });
    const start = new Date(dates[400]).toISOString().slice(0, 10);
    const full = paperRecord(dates, closes, start);
    const gap = full.targets[0].index + 3;
    const holed: Closes = { ...closes, SPY: closes.SPY.map((v, i) => (i === gap ? null : v)) };
    const record = paperRecord(dates, holed, start);
    // The return over the gap is not lost: once SPY has a bar again the book is where it would have been.
    expect(record.points.at(-1)!.benchmark).toBeCloseTo(full.points.at(-1)!.benchmark, 12);
  });

  it("has no record before the pin's first month end", () => {
    const { dates, closes } = market(300, { SPY: 0.001 });
    expect(paperRecord(dates, closes, "2030-01-01")).toEqual({ start: null, points: [], targets: [] });
  });

  it("takes this month's weights from the last completed month end", () => {
    const { dates, closes } = market(300, { SPY: 0.002 });
    const ends = completedMonthEnds(dates);
    expect(currentTarget(dates, closes)?.index).toBe(ends.at(-1));
  });
});
