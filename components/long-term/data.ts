// The long-term page's committed data, typed, for that page only (it holds every constituent, so importing this
// module anywhere else would pull about 100 kB into that page's bundle). Written by `python -m mlrank.run research
// --unblind` (research/, docs/ml-model.md).

import longTermJson from "@/lib/long-term.json";
import type { LongTermCandidate, LongTermData } from "@/lib/ml-research";

export const LONG_TERM = longTermJson as unknown as LongTermData;

export const CANDIDATES_BY_SYMBOL: ReadonlyMap<string, LongTermCandidate> = new Map(LONG_TERM.candidates.map((row) => [row.symbol, row]));

export const CANDIDATE_SYMBOLS: ReadonlySet<string> = new Set(CANDIDATES_BY_SYMBOL.keys());
