// Chart workstation settings (range or period mode, range, candle period, extended hours, studies, log scale), stored
// only in this browser under investseek:chart:v1 (lib/local-store.ts), so every quote page opens the way the investor left it.

import { createLocalStore } from "@/lib/local-store";
import type { ChartRange } from "@/types/api";

import { MODES, PERIODS, RANGES, type ChartMode, type ChartPeriod } from "./chart-utils";

export interface ChartSettings {
  /** Whether the toolbar picks a time range (1D to MAX) or what one candle stands for (daily to yearly candles). */
  mode: ChartMode;
  /** The range of the range mode. */
  range: ChartRange;
  /** The candle of the period mode: a day, week, month, quarter or year. */
  period: ChartPeriod;
  /** Show pre- and post-market bars on the 1D and 5D charts. */
  extended: boolean;
  ma20: boolean;
  ma50: boolean;
  ma200: boolean;
  bollinger: boolean;
  rsi: boolean;
  volume: boolean;
  log: boolean;
}

export type ChartStudy = "ma20" | "ma50" | "ma200" | "bollinger" | "rsi" | "volume" | "log";

export const CHART_STUDIES: readonly ChartStudy[] = ["ma20", "ma50", "ma200", "bollinger", "rsi", "volume", "log"];

export const CHART_SETTINGS_KEY = "investseek:chart:v1";

export const DEFAULT_CHART_SETTINGS: ChartSettings = Object.freeze({
  mode: "range",
  range: "1y",
  period: "day",
  extended: false,
  ma20: true,
  ma50: true,
  ma200: false,
  bollinger: false,
  rsi: false,
  volume: true,
  log: false,
});

/** Keeps known keys with valid values; anything else falls back to the default. */
export function sanitizeChartSettings(raw: unknown): ChartSettings {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return DEFAULT_CHART_SETTINGS;
  const r = raw as Record<string, unknown>;
  const flag = (key: keyof ChartSettings) => (typeof r[key] === "boolean" ? (r[key] as boolean) : (DEFAULT_CHART_SETTINGS[key] as boolean));
  return {
    mode: typeof r.mode === "string" && (MODES as readonly string[]).includes(r.mode) ? (r.mode as ChartMode) : DEFAULT_CHART_SETTINGS.mode,
    range: typeof r.range === "string" && (RANGES as readonly string[]).includes(r.range) ? (r.range as ChartRange) : DEFAULT_CHART_SETTINGS.range,
    period: typeof r.period === "string" && (PERIODS as readonly string[]).includes(r.period) ? (r.period as ChartPeriod) : DEFAULT_CHART_SETTINGS.period,
    extended: flag("extended"),
    ma20: flag("ma20"),
    ma50: flag("ma50"),
    ma200: flag("ma200"),
    bollinger: flag("bollinger"),
    rsi: flag("rsi"),
    volume: flag("volume"),
    log: flag("log"),
  };
}

export const chartSettingsStore = createLocalStore<ChartSettings>({
  key: CHART_SETTINGS_KEY,
  sanitize: sanitizeChartSettings,
  empty: DEFAULT_CHART_SETTINGS,
});

export function updateChartSettings(patch: Partial<ChartSettings>): void {
  chartSettingsStore.update((current) => ({ ...current, ...patch }));
}
