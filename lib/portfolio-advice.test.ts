import { describe, expect, it } from "vitest";

import longTermJson from "./long-term.json";
import { ADVICE_RULES, equalRiskWeights, portfolioAdvice, volatilityQuintile, YEAR_AHEAD_RISK } from "./portfolio-advice";
import type { PositionRisk, RiskReport } from "./portfolio-analytics";

function report(positions: Array<Partial<PositionRisk> & { symbol: string; value: number }>, extra: Partial<RiskReport> = {}): RiskReport {
  const total = positions.reduce((sum, p) => sum + p.value, 0);
  return {
    symbols: positions.map((p) => p.symbol),
    missingHistory: [],
    value: total,
    dates: [],
    values: [],
    benchmark: [],
    returns: [],
    sessions: 252,
    since: null,
    beta: 1,
    volatility: 0.18,
    varRatio: null,
    varAmount: null,
    maxDrawdown: null,
    positions: positions.map((p) => ({ weight: p.value / total, riskShare: null, beta: null, volatility: null, ...p })),
    correlation: { symbols: [], matrix: [], high: [], average: null },
    ...extra,
  };
}

const allStocks = () => true;

describe("YEAR_AHEAD_RISK", () => {
  it("is the long-term page's table", () => {
    expect(YEAR_AHEAD_RISK.bounds).toEqual(longTermJson.quintileBounds);
    expect(YEAR_AHEAD_RISK.deepDrawdown).toBe(longTermJson.risk.deepDrawdown);
    expect(YEAR_AHEAD_RISK.loss).toBe(longTermJson.risk.loss);
    expect(YEAR_AHEAD_RISK.quintiles).toEqual(longTermJson.risk.quintiles.map((q) => ({ deepDrawdownShare: q.deepDrawdownShare, lossShare: q.lossShare })));
  });

  it("puts a volatility in its quintile, edges in the upper one", () => {
    expect(volatilityQuintile(0.1)).toBe(1);
    expect(volatilityQuintile(YEAR_AHEAD_RISK.bounds[0])).toBe(2);
    expect(volatilityQuintile(0.33)).toBe(3);
    expect(volatilityQuintile(0.4)).toBe(4);
    expect(volatilityQuintile(0.9)).toBe(5);
  });
});

describe("equalRiskWeights", () => {
  it("weights by inverse volatility and skips missing ones", () => {
    const w = equalRiskWeights([0.1, 0.2, null, 0]);
    expect(w[0]).toBeCloseTo(2 / 3);
    expect(w[1]).toBeCloseTo(1 / 3);
    expect(w[2]).toBeNull();
    expect(w[3]).toBeNull();
  });
});

describe("portfolioAdvice", () => {
  it("lists trims and adds beyond the band, largest change first", () => {
    const advice = portfolioAdvice(
      report([
        { symbol: "TSLA", value: 60, volatility: 0.6 },
        { symbol: "KO", value: 20, volatility: 0.15 },
        { symbol: "MSFT", value: 20, volatility: 0.25 },
      ]),
      allStocks,
    );
    const by = Object.fromEntries(advice.positions.map((p) => [p.symbol, p]));
    expect(by.TSLA.action).toBe("trim");
    expect(by.KO.action).toBe("add");
    const sum = advice.positions.reduce((s, p) => s + (p.equalRiskWeight ?? 0), 0);
    expect(sum).toBeCloseTo(1);
    expect(by.TSLA.deltaAmount).toBeCloseTo(((1 / 0.6) / (1 / 0.6 + 1 / 0.15 + 1 / 0.25) - 0.6) * 100);
    expect(advice.rebalance[0].symbol).toBe("TSLA");
    expect(by.TSLA.quintile).toBe(5);
    expect(by.TSLA.deepDrawdownChance).toBe(YEAR_AHEAD_RISK.quintiles[4].deepDrawdownShare);
  });

  it("holds a position within the band", () => {
    const advice = portfolioAdvice(
      report([
        { symbol: "A", value: 50, volatility: 0.2 },
        { symbol: "B", value: 50, volatility: 0.21 },
      ]),
      allStocks,
    );
    expect(advice.rebalance).toEqual([]);
    expect(advice.positions.every((p) => p.action === "hold")).toBe(true);
  });

  it("gives funds no chance figure and leaves them out of the weighted chance", () => {
    const advice = portfolioAdvice(
      report([
        { symbol: "SPY", value: 50, volatility: 0.18 },
        { symbol: "NVDA", value: 50, volatility: 0.5 },
      ]),
      (s) => s !== "SPY",
    );
    expect(advice.positions.find((p) => p.symbol === "SPY")?.deepDrawdownChance).toBeNull();
    expect(advice.deepDrawdownChance).toBe(YEAR_AHEAD_RISK.quintiles[4].deepDrawdownShare);
    expect(advice.stockCoverage).toBeCloseTo(0.5);
  });

  it("raises each check at its threshold", () => {
    const advice = portfolioAdvice(
      report(
        [
          { symbol: "NVDA", value: 40, volatility: 0.55, riskShare: 0.6 },
          { symbol: "AMD", value: 30, volatility: 0.6, riskShare: 0.3 },
          { symbol: "KO", value: 30, volatility: 0.15, riskShare: 0.1 },
        ],
        {
          beta: 1.6,
          volatility: 0.35,
          correlation: { symbols: ["NVDA", "AMD", "KO"], matrix: [], high: [{ a: "NVDA", b: "AMD", r: 0.82 }], average: 0.4 },
        },
      ),
      allStocks,
    );
    const kinds = advice.checks.map((c) => c.kind);
    expect(kinds).toEqual(["weight", "weight", "weight", "riskShare", "pair", "beta", "volatility", "effective", "deepDrawdown"]);
    expect(advice.checks.find((c) => c.kind === "pair")).toMatchObject({ a: "NVDA", b: "AMD", weight: 0.7 });
  });

  it("is quiet for a balanced portfolio", () => {
    const rows = ["A", "B", "C", "D", "E", "F", "G", "H"].map((symbol) => ({ symbol, value: 10, volatility: 0.2, riskShare: 0.125 }));
    const advice = portfolioAdvice(report(rows), allStocks);
    expect(advice.checks).toEqual([]);
    expect(ADVICE_RULES.minEffective).toBeLessThan(8);
  });
});
