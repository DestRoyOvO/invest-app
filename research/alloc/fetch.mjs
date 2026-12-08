// One-off downloader for the asset-allocation research (not part of the app).
// Run from the repository root: node research/alloc/fetch.mjs
// Writes out/alloc/bars/<SYMBOL>.json with Yahoo daily bars (close and adjusted close) and the symbol Yahoo answered for.
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import YahooFinance from "yahoo-finance2";

const SYMBOLS = [
  // ETFs the model would hold
  "SPY", "QQQ", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "SHY", "LQD", "AGG", "BIL", "GLD", "DBC",
  // longer-history index mutual funds and indices used as proxies before the ETFs listed
  "VFINX", "NAESX", "VGTSX", "VEIEX", "VGSIX", "VUSTX", "VFITX", "VFISX", "VWESX", "GC=F", "^SPGSCI", "^IRX",
];
const dir = join("out", "alloc", "bars");
mkdirSync(dir, { recursive: true });
const yf = new YahooFinance({ suppressNotices: ["yahooSurvey", "ripHistorical"] });
const failed = [];
for (const symbol of SYMBOLS) {
  try {
    const chart = await yf.chart(symbol, { period1: new Date("1985-01-01T00:00:00Z"), interval: "1d", events: "div|split" }, { validateResult: false });
    const quotes = (chart.quotes ?? []).map((q) => ({
      d: new Date(q.date).toISOString().slice(0, 10),
      o: q.open ?? null, h: q.high ?? null, l: q.low ?? null, c: q.close ?? null, a: q.adjclose ?? null, v: q.volume ?? null,
    }));
    const answered = chart.meta?.symbol ?? null;
    writeFileSync(join(dir, `${symbol.replace(/[^A-Za-z0-9]/g, "_")}.json`), JSON.stringify({ symbol, answered, fetchedAt: new Date().toISOString(), quotes }));
    console.log(`${symbol} (${answered}) ${quotes.length} bars ${quotes[0]?.d} .. ${quotes.at(-1)?.d}`);
  } catch (error) {
    failed.push(symbol);
    console.error(`${symbol}: ${String(error).slice(0, 200)}`);
  }
}
console.log(failed.length ? `FAILED: ${failed.join(", ")}` : "ALL OK");
