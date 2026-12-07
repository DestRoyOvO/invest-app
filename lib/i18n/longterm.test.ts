import { describe, expect, it } from "vitest";

import { helpMessages } from "./help";
import { labMessages } from "./lab";
import { longtermMessages } from "./longterm";

function strings(node: unknown): string[] {
  if (typeof node === "string") return [node];
  if (node && typeof node === "object") return Object.values(node).flatMap(strings);
  return [];
}

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("long-term copy", () => {
  it("uses no em dashes in either language", () => {
    const all = [longtermMessages.en, longtermMessages.zh, labMessages.en.ml, labMessages.zh.ml].flatMap(strings);
    expect(all.length).toBeGreaterThan(150);
    expect(all.filter((text) => text.includes("—"))).toEqual([]);
  });

  it("keeps the same placeholders in English and Chinese", () => {
    const en = strings(longtermMessages.en);
    const zh = strings(longtermMessages.zh);
    expect(zh.length).toBe(en.length);
    en.forEach((text, i) => expect(placeholders(zh[i]), text).toEqual(placeholders(text)));
  });

  it("never tells the reader what to buy", () => {
    // The page describes risk and history. Words of advice may appear only where the copy says it gives none.
    const advice = /\b(buy|sell|recommend\w*|advice|should)\b/i;
    const flagged = strings(longtermMessages.en).filter((text) => advice.test(text));
    for (const text of flagged) expect(text).toMatch(/not a recommendation|recommends a stock|nothing here is advice|Nothing on this page/i);
    const zh = strings(longtermMessages.zh).filter((text) => /买入|卖出|建议|推荐/.test(text));
    for (const text of zh) expect(text).toMatch(/不推荐|不是推荐|不构成任何建议/);
  });

  it("names the page the same in the registry and on the page", () => {
    expect(helpMessages.en.functions.lt.label).toBe(longtermMessages.en.title);
    expect(helpMessages.zh.functions.lt.label).toBe(longtermMessages.zh.title);
  });
});
