import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/providers/PrefsProvider", async () => {
  const { MESSAGES } = await import("@/lib/i18n/messages");
  return { usePrefs: () => ({ t: MESSAGES.en, lang: "en" }) };
});

import { DEFAULT_CHART_SETTINGS, type ChartStudy } from "./chart-settings";
import { PeriodPicker, RangePicker, StudiesPanel } from "./ChartToolbar";

// The chart toolbar as server-rendered markup: the studies menu's switches (the open menu of the quote page's chart)
// and the two pickers that share one place, the ranges and the candle periods.

const REASON = "No volume data for ^TNX";

const render = (unavailable?: Partial<Record<ChartStudy, string>>) =>
  renderToStaticMarkup(
    createElement(StudiesPanel, { id: "studies", settings: { ...DEFAULT_CHART_SETTINGS, volume: true }, onChange: () => undefined, unavailable }),
  );

/** Each switch's markup, by its label. */
function switches(markup: string): Map<string, string> {
  const found = new Map<string, string>();
  for (const [button] of markup.matchAll(/<button[^>]*role="switch".*?<\/button>/g)) {
    const label = /<span id="[^"]*-label"[^>]*>([^<]*)<\/span>/.exec(button)?.[1];
    if (label) found.set(label, button);
  }
  return found;
}

describe("StudiesPanel", () => {
  it("keeps the reason a study is unavailable out of its dimmed, disabled switch, and describes the menu with it", () => {
    const markup = render({ volume: REASON });
    const volume = switches(markup).get("Volume")!;
    expect(volume).toContain('aria-checked="false"');
    expect(volume).toContain('disabled=""');
    expect(volume).not.toContain(REASON);
    expect(volume).not.toContain("aria-describedby");

    // A line of its own after the switch, in the quiet text color at full opacity.
    const reason = /<p id="([^"]+)" class="([^"]+)">([^<]*)<\/p>/.exec(markup);
    expect(reason?.[3]).toBe(REASON);
    expect(markup.indexOf(reason![0])).toBeGreaterThan(markup.indexOf(volume));
    const classes = reason![2].split(" ");
    expect(classes).toContain("text-fg-3");
    expect(classes.some((token) => token.includes("opacity"))).toBe(false);

    // Tab skips the disabled switch, so the group carries the reason for screen readers.
    const group = /<div id="studies" role="group"[^>]*>/.exec(markup)![0];
    expect(group).toContain(`aria-describedby="${reason![1]}"`);

    // The other studies stay available.
    for (const [label, button] of switches(markup)) {
      if (label !== "Volume") expect(button, label).not.toContain('disabled=""');
    }
  });

  it("follows the saved settings, without reasons or a description, when the symbol can draw every study", () => {
    const markup = render();
    expect(switches(markup).size).toBe(7);
    expect(switches(markup).get("Volume")).toContain('aria-checked="true"');
    expect(markup).not.toContain('disabled=""');
    expect(markup).not.toContain("aria-describedby");
    expect(markup).not.toContain("<p");
  });
});

/** A picker's radios in order: each button's label, whether it is the checked one and whether Tab stops on it. */
function radios(markup: string): Array<{ label: string; checked: boolean; tabStop: boolean }> {
  return [...markup.matchAll(/<button[^>]*role="radio"[^>]*>([^<]*)<\/button>/g)].map(([button, label]) => ({
    label,
    checked: button.includes('aria-checked="true"'),
    tabStop: button.includes('tabindex="0"'),
  }));
}

describe("PeriodPicker", () => {
  const markup = renderToStaticMarkup(createElement(PeriodPicker, { value: "month", onChange: () => undefined }));

  it("offers the five candle periods in one radio group, from days to years", () => {
    expect(markup).toMatch(/^<div role="radiogroup" aria-label="Candle period"/);
    expect(radios(markup).map((radio) => radio.label)).toEqual(["Daily", "Weekly", "Monthly", "Quarterly", "Yearly"]);
  });

  it("checks the chosen period and makes it the group's one tab stop", () => {
    expect(radios(markup).filter((radio) => radio.checked).map((radio) => radio.label)).toEqual(["Monthly"]);
    expect(radios(markup).filter((radio) => radio.tabStop).map((radio) => radio.label)).toEqual(["Monthly"]);
  });

  it("is drawn like the ranges it takes the place of", () => {
    const ranges = renderToStaticMarkup(createElement(RangePicker, { value: "1y", onChange: () => undefined }));
    const classOf = (html: string, checked: boolean) => new RegExp(`aria-checked="${checked}"[^>]*class="([^"]*)"`).exec(html)?.[1];
    expect(classOf(markup, true)).toBeTruthy();
    expect(classOf(markup, true)).toBe(classOf(ranges, true));
    expect(classOf(markup, false)).toBe(classOf(ranges, false));
  });
});
