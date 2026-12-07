import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { DailyBar } from "../lib/bars";
import { SECTOR_KEYS } from "../lib/universe";

import { answeredSymbol, cacheFileOf, compareWithQuotes, needsDownload, QUOTE_TOLERANCE, splitProblems, type StoredFile } from "./ml-bars";
import { checkConstituents, GICS_TO_SECTOR, parseConstituents, type Constituent, type UniverseFile } from "./ml-universe";

// The two scripts that feed the offline ML research: the constituent list and the bar download. Their network calls
// are not exercised here; the parsing and the identity checks are.

const PAGE = `
<table id="constituents"><tbody>
<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>GICS Sub-Industry</th><th>Headquarters Location</th><th>Date added</th><th>CIK</th><th>Founded</th></tr>
<tr><td><a href="#">MMM</a></td><td>3M</td><td>Industrials</td><td>Industrial Conglomerates</td><td>Saint Paul</td><td>1957-03-04</td><td>66740</td><td>1902</td></tr>
<tr><td>BRK.B</td><td>Berkshire Hathaway<sup>[1]</sup></td><td>Financials</td><td>Multi-Sector Holdings</td><td>Omaha</td><td>2010-02-16</td><td>1067983</td><td>1839</td></tr>
<tr><td>AAA</td><td>No Date Corp</td><td>Health Care</td><td>Biotechnology</td><td>Boston</td><td></td><td>1</td><td>2001</td></tr>
</tbody></table>
<table id="changes"><tbody><tr><th>Date</th></tr><tr><td>2026-01-01</td></tr></tbody></table>`;

function constituent(symbol: string): Constituent {
  return { symbol, name: symbol, sector: "technology", gicsSector: "Information Technology", subIndustry: "Software", dateAdded: "2001-01-01" };
}

describe("the constituent list", () => {
  it("reads the constituents table, in Yahoo's spelling and sorted", () => {
    expect(parseConstituents(PAGE)).toEqual([
      { symbol: "AAA", name: "No Date Corp", sector: "healthcare", gicsSector: "Health Care", subIndustry: "Biotechnology", dateAdded: null },
      { symbol: "BRK-B", name: "Berkshire Hathaway", sector: "financials", gicsSector: "Financials", subIndustry: "Multi-Sector Holdings", dateAdded: "2010-02-16" },
      { symbol: "MMM", name: "3M", sector: "industrials", gicsSector: "Industrials", subIndustry: "Industrial Conglomerates", dateAdded: "1957-03-04" },
    ]);
  });

  it("stops on a page it cannot read", () => {
    expect(() => parseConstituents("<table id='other'></table>")).toThrow(/no table with id constituents/);
    expect(() => parseConstituents(PAGE.replace("<th>Date added</th>", "<th>Joined</th>"))).toThrow(/no "date added" column/);
    expect(() => parseConstituents(PAGE.replace("<td>Industrials</td>", "<td>Conglomerates</td>"))).toThrow(/Unreadable row/);
  });

  it("maps every GICS sector to a sector of the app", () => {
    expect(Object.keys(GICS_TO_SECTOR)).toHaveLength(11);
    expect([...new Set(Object.values(GICS_TO_SECTOR))].sort()).toEqual([...SECTOR_KEYS].sort());
  });

  it("refuses a list that cannot be the index", () => {
    const rows = Array.from({ length: 500 }, (_, i) => constituent(`S${String.fromCharCode(65 + (i % 26))}${String.fromCharCode(65 + Math.floor(i / 26))}`));
    expect(() => checkConstituents(rows)).not.toThrow();
    expect(() => checkConstituents(rows.slice(0, 100))).toThrow(/about 500/);
    expect(() => checkConstituents([...rows.slice(1), rows[1]])).toThrow(/appears twice/);
    expect(() => checkConstituents([...rows.slice(1), constituent("BRK.B")])).toThrow(/Unexpected symbol/);
  });

  it("is committed in a state the checks accept", () => {
    const file = JSON.parse(readFileSync("research/universe/sp500.json", "utf8")) as UniverseFile;
    expect(() => checkConstituents(file.constituents)).not.toThrow();
    expect(file.count).toBe(file.constituents.length);
    expect(file.source).toContain("wikipedia.org");
    for (const row of file.constituents) expect(SECTOR_KEYS).toContain(row.sector);
    for (const symbol of ["AAPL", "BRK-B", "GOOG", "GOOGL"]) expect(file.constituents.some((row) => row.symbol === symbol)).toBe(true);
  });
});

describe("the bar download's identity checks", () => {
  const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
  const bar = (iso: string, c: number): DailyBar => ({ t: day(iso), o: c, h: c, l: c, c, adjClose: c, v: 1 });
  const bars = {
    AAPL: [bar("2026-11-09", 300), bar("2026-11-10", 303)],
    ABBV: [bar("2026-11-09", 200), bar("2026-11-10", 202)],
  };
  // 12:00 in New York on 2026-11-11, as a Date and as Yahoo's epoch seconds.
  const noon = new Date("2026-11-11T17:00:00Z");

  it("reads the symbol Yahoo answered for", () => {
    expect(answeredSymbol({ meta: { symbol: "abbv" } })).toBe("ABBV");
    expect(answeredSymbol({ meta: {} })).toBeNull();
    expect(answeredSymbol({})).toBeNull();
  });

  it("accepts closes that match the live quote's previous close", () => {
    const quotes = [
      { symbol: "AAPL", regularMarketTime: noon, regularMarketPreviousClose: 303 * (1 + QUOTE_TOLERANCE / 2) },
      { symbol: "ABBV", regularMarketTime: noon.getTime() / 1000, regularMarketPreviousClose: 202 },
    ];
    expect(compareWithQuotes(bars, quotes)).toEqual({ checked: 2, withoutQuote: [], mismatched: [] });
  });

  it("catches one ticker's prices stored under another name", () => {
    const swapped = { AAPL: bars.ABBV, ABBV: bars.ABBV };
    const quotes = [
      { symbol: "AAPL", regularMarketTime: noon, regularMarketPreviousClose: 303 },
      { symbol: "ABBV", regularMarketTime: noon, regularMarketPreviousClose: 202 },
    ];
    expect(compareWithQuotes(swapped, quotes).mismatched).toEqual([{ symbol: "AAPL", bar: 202, quote: 303 }]);
  });

  it("compares with the close before the quote's own session, and lists symbols without a quote", () => {
    // A quote from the last bar's session: its previous close is the bar before.
    const sameDay = [{ symbol: "AAPL", regularMarketTime: new Date("2026-11-10T20:00:00Z"), regularMarketPreviousClose: 300 }];
    expect(compareWithQuotes(bars, sameDay)).toEqual({ checked: 1, withoutQuote: ["ABBV"], mismatched: [] });
    expect(compareWithQuotes({ AAPL: [] }, [{ symbol: "AAPL", regularMarketTime: noon, regularMarketPreviousClose: 303 }]).mismatched).toHaveLength(1);
  });
});

describe("the bar download's cache file", () => {
  // A daily chart as the library hands it over: rows stamped at the session open in New York (14:30 UTC in winter,
  // 13:30 in summer). Yahoo sends an event's time in epoch seconds and the library turns it into a Date; both shapes
  // are read.
  const open = (iso: string) => new Date(`${iso}T14:30:00Z`);
  const row = (iso: string, close: number) => ({ date: open(iso), open: close, high: close, low: close, close, adjclose: close, volume: 10 });
  const FROM = "1998-01-01";
  const AT = "2026-11-11T22:00:00.000Z";
  const chart = {
    meta: { symbol: "AAPL", gmtoffset: -18_000 },
    quotes: [row("2020-08-28", 124.8), row("2020-08-31", 129.04)],
    events: {
      // Out of order on purpose: one in Yahoo's epoch seconds, one as the library's Date in the summer session.
      splits: [
        { date: new Date("2020-08-31T13:30:00Z"), numerator: 4, denominator: 1, splitRatio: "4:1" },
        { date: open("2014-06-09").getTime() / 1000, numerator: 7, denominator: 1, splitRatio: "7:1" },
      ],
    },
  };
  const SEVEN = { t: Date.parse("2014-06-09T00:00:00Z"), numerator: 7, denominator: 1, ratio: "7:1" };
  const FOUR = { t: Date.parse("2020-08-31T00:00:00Z"), numerator: 4, denominator: 1, ratio: "4:1" };

  it("keeps the split events of the same answer as the bars, oldest first, on their session dates", () => {
    const file = cacheFileOf("AAPL", FROM, AT, chart);
    expect(file.bars.map((b) => b.c)).toEqual([124.8, 129.04]);
    expect(file.splits).toEqual([SEVEN, FOUR]);
    // The split is dated on the first session at the new price: the bar before it is the one to multiply back.
    expect(file.splits[1].t).toBe(file.bars[1].t);
  });

  it("stores an empty list for a symbol that never split, so the reader can tell it from a file without events", () => {
    expect(cacheFileOf("AAPL", FROM, AT, { ...chart, events: {} }).splits).toEqual([]);
    expect(cacheFileOf("AAPL", FROM, AT, { meta: chart.meta, quotes: chart.quotes }).splits).toEqual([]);
  });

  it("refuses an answer for another symbol and an answer without bars", () => {
    expect(() => cacheFileOf("ABBV", FROM, AT, chart)).toThrow(/asked for ABBV, Yahoo answered for AAPL/);
    expect(() => cacheFileOf("AAPL", FROM, AT, { meta: chart.meta, quotes: [] })).toThrow(/no bars/);
  });

  it("refuses an answer with a split event it cannot read: the prices are adjusted for it all the same", () => {
    const unreadable = { date: open("2019-01-02").getTime() / 1000, numerator: 0, denominator: 1, splitRatio: "0:1" };
    expect(() => cacheFileOf("AAPL", FROM, AT, { ...chart, events: { splits: [...chart.events.splits, unreadable] } })).toThrow(/Yahoo lists 3 split events and 2 could be read/);
    // The same list keyed by timestamp, as with return: "object".
    const keyed = Object.fromEntries([...chart.events.splits, { ...unreadable, numerator: null }].map((event, index) => [String(index), event]));
    expect(() => cacheFileOf("AAPL", FROM, AT, { ...chart, events: { splits: keyed } })).toThrow(/Yahoo lists 3 split events and 2 could be read/);
  });

  it("refuses an answer that lost a split the cache file holds, and keeps the file", () => {
    const answerWithout = { ...chart, events: { splits: [chart.events.splits[1]] } }; // only the 7:1 of 2014
    expect(() => cacheFileOf("AAPL", FROM, AT, answerWithout, { from: FROM, splits: [SEVEN, FOUR] })).toThrow(/no longer lists the split of 2020-08-31 \(4:1\) that the cache file holds/);
    expect(() => cacheFileOf("AAPL", FROM, AT, { ...chart, events: {} }, { from: FROM, splits: [FOUR] })).toThrow(/no longer lists the split of 2020-08-31/);
    // A changed ratio on the same date is a lost split too.
    expect(() => cacheFileOf("AAPL", FROM, AT, chart, { from: FROM, splits: [{ ...FOUR, numerator: 2, ratio: "2:1" }] })).toThrow(/2020-08-31 \(2:1\)/);
    // The same list, a longer one, a file from before the events were kept, a file that starts elsewhere, no file.
    expect(cacheFileOf("AAPL", FROM, AT, chart, { from: FROM, splits: [SEVEN, FOUR] }).splits).toEqual([SEVEN, FOUR]);
    expect(cacheFileOf("AAPL", FROM, AT, chart, { from: FROM, splits: [FOUR] }).splits).toEqual([SEVEN, FOUR]);
    expect(cacheFileOf("AAPL", FROM, AT, answerWithout, { from: FROM }).splits).toEqual([SEVEN]);
    expect(cacheFileOf("AAPL", FROM, AT, answerWithout, { from: "2019-01-01", splits: [SEVEN, FOUR] }).splits).toEqual([SEVEN]);
    expect(cacheFileOf("AAPL", FROM, AT, answerWithout, null).splits).toEqual([SEVEN]);
  });

  it("downloads a symbol again when its file is missing, starts elsewhere, holds no split events or is a day old", () => {
    const now = Date.parse(AT);
    const hoursAgo = (hours: number) => new Date(now - hours * 3_600_000).toISOString();
    const file = (fetchedAt: string, extra: Partial<StoredFile> = {}): StoredFile => ({ symbol: "AAPL", fetchedAt, from: FROM, bars: [], ...extra });
    expect(needsDownload(null, FROM, now)).toBe(true);
    expect(needsDownload(file(hoursAgo(1)), FROM, now)).toBe(true); // written before the events were kept
    expect(needsDownload(file(hoursAgo(1), { splits: null as unknown as undefined }), FROM, now)).toBe(true);
    expect(needsDownload(file(hoursAgo(1), { splits: [] }), FROM, now)).toBe(false); // never split: complete
    expect(needsDownload(file(hoursAgo(19.9), { splits: [FOUR] }), FROM, now)).toBe(false);
    expect(needsDownload(file(hoursAgo(20.1), { splits: [FOUR] }), FROM, now)).toBe(true);
    expect(needsDownload(file(hoursAgo(1), { splits: [] }), "1990-01-01", now)).toBe(true);
  });

  it("tells a cache without split lists from answers without split events", () => {
    const stocks = Array.from({ length: 50 }, (_, i) => `S${i}`);
    const none = Object.fromEntries(stocks.map((symbol) => [symbol, 0]));
    const yahoo = "Yahoo listed no split for any stock: the events are missing from its answers.";
    expect(splitProblems(stocks, none, [])).toEqual([yahoo]);
    expect(splitProblems(stocks, { ...none, S7: 1 }, [])).toEqual([]);
    expect(splitProblems(stocks.slice(0, 49), none, [])).toEqual([]); // too few stocks to expect a split
    // Files without a list, or no files at all, say nothing about Yahoo's answers.
    expect(splitProblems(stocks, {}, stocks)).toEqual([`No split events in the cache file of ${stocks.join(", ")}: download again without --offline.`]);
    expect(splitProblems(stocks, {}, [])).toEqual([]);
    const rest = Object.fromEntries(stocks.slice(1).map((symbol) => [symbol, 0]));
    expect(splitProblems(stocks, rest, ["S0", "SPY"])).toEqual(["No split events in the cache file of S0, SPY: download again without --offline."]);
  });
});
