/**
 * The S&P 500 constituent list for the offline ML ranking research (npm run ml:universe).
 *
 * Reads the constituents table of Wikipedia's "List of S&P 500 companies" and writes research/universe/sp500.json:
 * the Yahoo symbol, the company name, the GICS sector with the app's sector key, and the date the stock joined the
 * index. The list is today's membership, so every study on it carries survivorship bias (delisted and removed
 * companies are missing); the date added lets the research keep a stock out of a cross-section before it was in the
 * index, which removes the look-ahead of "it will be added later" but not the missing losers.
 *
 * The request carries a generic client name and nothing about the user or the machine.
 *
 * Usage: npm run ml:universe -- [--out research/universe/sp500.json]
 */

import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

import { load } from "cheerio/slim";

import type { SectorKey } from "../types/api";

export const SP500_SOURCE = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies";

/** GICS sector names as Wikipedia prints them, to the app's sector keys (lib/universe.ts). */
export const GICS_TO_SECTOR: Readonly<Record<string, SectorKey>> = {
  "Information Technology": "technology",
  "Communication Services": "communication",
  "Consumer Discretionary": "consumer-discretionary",
  "Consumer Staples": "consumer-staples",
  "Health Care": "healthcare",
  Financials: "financials",
  Industrials: "industrials",
  Energy: "energy",
  Materials: "materials",
  Utilities: "utilities",
  "Real Estate": "real-estate",
};

export interface Constituent {
  /** Yahoo's spelling: class shares use a dash (BRK-B), where the index uses a dot (BRK.B). */
  symbol: string;
  name: string;
  sector: SectorKey;
  gicsSector: string;
  subIndustry: string;
  /** ISO date the stock joined the index, or null when the table does not say. */
  dateAdded: string | null;
}

export interface UniverseFile {
  source: string;
  license: string;
  retrievedAt: string;
  count: number;
  constituents: Constituent[];
}

/** The constituents table of the page's HTML. Throws when the table or one of its columns is missing. */
export function parseConstituents(html: string): Constituent[] {
  const $ = load(html);
  const table = $("table#constituents").first();
  if (table.length === 0) throw new Error("The page has no table with id constituents.");
  const headers = table
    .find("tr")
    .first()
    .find("th")
    .map((_, th) => $(th).text().trim().toLowerCase())
    .get();
  const column = (name: string) => {
    const index = headers.findIndex((header) => header.startsWith(name));
    if (index < 0) throw new Error(`The constituents table has no "${name}" column (found: ${headers.join(", ")}).`);
    return index;
  };
  const at = { symbol: column("symbol"), name: column("security"), sector: column("gics sector"), sub: column("gics sub"), added: column("date added") };

  const rows: Constituent[] = [];
  table.find("tr").each((_, tr) => {
    const cells = $(tr).find("td");
    if (cells.length === 0) return;
    const text = (index: number) => $(cells[index]).text().replace(/\[[^\]]*\]/g, "").trim();
    const raw = text(at.symbol);
    const gicsSector = text(at.sector);
    const sector = GICS_TO_SECTOR[gicsSector];
    if (!raw || !sector) throw new Error(`Unreadable row: symbol "${raw}", sector "${gicsSector}".`);
    rows.push({
      symbol: raw.toUpperCase().replace(/\./g, "-"),
      name: text(at.name),
      sector,
      gicsSector,
      subIndustry: text(at.sub),
      dateAdded: text(at.added).match(/\d{4}-\d{2}-\d{2}/)?.[0] ?? null,
    });
  });
  return rows.sort((a, b) => (a.symbol < b.symbol ? -1 : a.symbol > b.symbol ? 1 : 0));
}

/** Stops on a list that cannot be the index: a wrong size, a repeated symbol or a symbol Yahoo could not take. */
export function checkConstituents(rows: readonly Constituent[]): void {
  if (rows.length < 480 || rows.length > 520) throw new Error(`Expected about 500 constituents, found ${rows.length}.`);
  const seen = new Set<string>();
  for (const row of rows) {
    if (!/^[A-Z][A-Z0-9]*(-[A-Z])?$/.test(row.symbol)) throw new Error(`Unexpected symbol "${row.symbol}".`);
    if (seen.has(row.symbol)) throw new Error(`"${row.symbol}" appears twice.`);
    seen.add(row.symbol);
  }
}

function arg(name: string, fallback: string): string {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

async function main() {
  const outPath = arg("out", "research/universe/sp500.json");
  const response = await fetch(SP500_SOURCE, { headers: { "User-Agent": "investseek-research/0.3 (offline research script)", Accept: "text/html" } });
  if (!response.ok) throw new Error(`${SP500_SOURCE} answered ${response.status}.`);
  const constituents = parseConstituents(await response.text());
  checkConstituents(constituents);
  const file: UniverseFile = {
    source: SP500_SOURCE,
    license: "Wikipedia contributors, CC BY-SA 4.0",
    retrievedAt: new Date().toISOString(),
    count: constituents.length,
    constituents,
  };
  mkdirSync(dirname(outPath), { recursive: true });
  writeFileSync(outPath, `${JSON.stringify(file, null, 2)}\n`);
  const bySector = new Map<string, number>();
  for (const row of constituents) bySector.set(row.sector, (bySector.get(row.sector) ?? 0) + 1);
  const undated = constituents.filter((row) => row.dateAdded === null).map((row) => row.symbol);
  console.log(`Wrote ${outPath}: ${constituents.length} constituents.`);
  console.log([...bySector.entries()].map(([sector, n]) => `${sector} ${n}`).join(", "));
  console.log(undated.length > 0 ? `No date added: ${undated.join(", ")}` : "Every constituent has a date added.");
}

// Runs only as a script, so a test can import the parser.
if (/ml-universe\.[cm]?[jt]s$/.test(process.argv[1] ?? "")) {
  main().catch((error: unknown) => {
    console.error(error);
    process.exit(1);
  });
}
