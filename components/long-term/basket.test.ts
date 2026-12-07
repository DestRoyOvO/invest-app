import { describe, expect, it } from "vitest";

import type { LongTermCandidate } from "@/lib/ml-research";
import { annualizedVolatility, dailyReturns, maxDrawdown, type AlignedCloses } from "@/lib/risk";
import type { SectorKey } from "@/types/api";

import { basketQuery, basketRisk, equalPositions, MAX_BASKET, parseBasketParam, quintileCounts, sectorCounts, starterBasket, toggleSymbol } from "./basket";
import { CANDIDATES_BY_SYMBOL, LONG_TERM } from "./data";

function candidate(symbol: string, volatility: number, sector: SectorKey, quintile: LongTermCandidate["quintile"] = 1): LongTermCandidate {
  return { symbol, name: symbol, sector, quintile, volatility, beta: 1, forecastVolatility: volatility, maxDrawdown: -0.2 };
}

const ROWS = [
  candidate("A", 0.1, "utilities"),
  candidate("B", 0.11, "utilities"),
  candidate("C", 0.12, "utilities"),
  candidate("D", 0.13, "energy", 2),
  candidate("E", 0.14, "financials", 3),
  candidate("F", 0.15, "energy", 5),
];
const BY_SYMBOL = new Map(ROWS.map((row) => [row.symbol, row]));

describe("starter basket", () => {
  it("takes the calmest names within the sector cap", () => {
    expect(starterBasket(ROWS, 4, 2)).toEqual(["A", "B", "D", "E"]);
    expect(starterBasket([...ROWS].reverse(), 3, 1)).toEqual(["A", "D", "E"]);
  });

  it("stops when the universe runs out", () => {
    expect(starterBasket(ROWS, 10, 1)).toEqual(["A", "D", "E"]);
  });

  it("spreads the default starter across the real constituents", () => {
    const starter = starterBasket(LONG_TERM.candidates);
    expect(starter).toHaveLength(10);
    const sectors = sectorCounts(starter, CANDIDATES_BY_SYMBOL);
    expect(Math.max(...sectors.map((row) => row.count))).toBeLessThanOrEqual(2);
    expect(sectors.length).toBeGreaterThanOrEqual(5);
    expect(quintileCounts(starter, CANDIDATES_BY_SYMBOL)[0]).toBe(10);
  });
});

describe("basket membership and the address bar", () => {
  it("adds, removes and refuses past the limit", () => {
    expect(toggleSymbol(["A"], "B")).toEqual({ basket: ["A", "B"], full: false });
    expect(toggleSymbol(["A", "B"], "A")).toEqual({ basket: ["B"], full: false });
    expect(toggleSymbol(["A", "B"], "C", 2)).toEqual({ basket: ["A", "B"], full: true });
    expect(toggleSymbol(["A", "B"], "B", 2)).toEqual({ basket: ["A"], full: false });
  });

  it("reads only known symbols, once each, up to the limit", () => {
    const known = new Set(["KO", "PG", "BRK-B"]);
    expect(parseBasketParam("ko, PG,XXXX,KO,brk-b", known)).toEqual(["KO", "PG", "BRK-B"]);
    expect(parseBasketParam("KO,PG,BRK-B", known, 2)).toEqual(["KO", "PG"]);
    expect(parseBasketParam(null, known)).toEqual([]);
    expect(parseBasketParam("<script>", known)).toEqual([]);
  });

  it("round-trips through the query string", () => {
    expect(basketQuery([])).toBe("");
    expect(basketQuery(["KO", "BRK-B"])).toBe("basket=KO,BRK-B");
    expect(parseBasketParam(new URLSearchParams(basketQuery(["KO", "BRK-B"])).get("basket"), new Set(["KO", "BRK-B"]))).toEqual(["KO", "BRK-B"]);
  });

  it("fits the history route with the benchmark", () => {
    expect(MAX_BASKET).toBe(24);
  });
});

describe("basket risk", () => {
  const dates = Array.from({ length: 6 }, (_, i) => Date.UTC(2026, 0, 5 + i));
  const history: AlignedCloses = {
    dates,
    closes: {
      X: [10, 11, 12, 11, 12, 13],
      Y: [100, 90, 95, 100, 98, 104],
      Z: [null, null, null, null, null, null],
      SPY: [400, 404, 408, 404, 410, 412],
    },
  };

  it("puts the same amount in every name that has a close", () => {
    const positions = equalPositions(["X", "Y", "Z", "NONE"], history);
    expect(positions.map((p) => p.symbol)).toEqual(["X", "Y"]);
    expect(positions.map((p) => p.value)).toEqual([1, 1]);
    expect(positions[0].shares).toBeCloseTo(1 / 13);
    expect(positions[1].shares).toBeCloseTo(1 / 104);
  });

  it("values the basket as shares held over the history", () => {
    const { report, marketVolatility, missing } = basketRisk(["X", "Y", "Z"], history);
    expect(report.symbols).toEqual(["X", "Y"]);
    expect(missing).toEqual(["Z"]);
    const values = dates.map((_, i) => history.closes.X[i]! / 13 + history.closes.Y[i]! / 104);
    expect(report.values.map((v) => v ?? NaN)).toEqual(values.map((v) => expect.closeTo(v, 12)));
    expect(report.maxDrawdown?.depth).toBeCloseTo(maxDrawdown(values)!.depth, 12);
    expect(marketVolatility).toBeCloseTo(annualizedVolatility(dailyReturns(history.closes.SPY))!, 12);
    expect(report.correlation.symbols).toEqual(["X", "Y"]);
  });

  it("reports nothing for a basket without prices", () => {
    const { report, missing } = basketRisk(["Z"], history);
    expect(report.symbols).toEqual([]);
    expect(report.volatility).toBeNull();
    expect(missing).toEqual(["Z"]);
  });
});

describe("basket mix", () => {
  it("counts names by fifth and by sector", () => {
    expect(quintileCounts(["A", "D", "E", "F", "NONE"], BY_SYMBOL)).toEqual([1, 1, 1, 0, 1]);
    expect(sectorCounts(["A", "D", "F", "E", "NONE"], BY_SYMBOL)).toEqual([
      { sector: "energy", count: 2, share: 0.5 },
      { sector: "utilities", count: 1, share: 0.25 },
      { sector: "financials", count: 1, share: 0.25 },
    ]);
    expect(sectorCounts([], BY_SYMBOL)).toEqual([]);
  });
});
