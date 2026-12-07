"use client";

import { useState } from "react";

import { ScrollRegion } from "@/components/lab/ScrollRegion";
import { pct } from "@/components/lab/stats-format";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { Panel } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { Whisker } from "@/components/ui/Whisker";
import { formatInteger, tpl } from "@/lib/format";
import type { FundWindow } from "@/lib/ml-research";

import { LONG_TERM } from "./data";

// Holding the whole market (#core): every holding period in an index fund's history, by length. Returns are history,
// not prices moving now, so they are neutral ink; the whisker's dot turns accent only when the whole 5% to 95% range
// sits above zero.

export function FundWindowsPanel() {
  const { t, lang } = usePrefs();
  const l = t.longterm.funds;
  const funds = LONG_TERM.funds;
  const [symbol, setSymbol] = useState(funds[0]?.symbol ?? "");
  const fund = funds.find((row) => row.symbol === symbol) ?? funds[0];
  if (!fund) return null;

  const name = (code: string) => (code in l.names ? l.names[code as keyof typeof l.names] : code);
  // One track for every row, so a longer holding period visibly narrows the range.
  const low = Math.min(0, ...fund.windows.map((row) => row.annualReturn.p05));
  const high = Math.max(0, ...fund.windows.map((row) => row.annualReturn.p95));
  const drawdown = fund.deepestDrawdown;
  const signed = (value: number) => <span className="num">{pct(value, 1, true)}</span>;

  const columns: DataTableColumn<FundWindow>[] = [
    { key: "held", header: l.cols.held, width: "4.5rem", render: (row) => <span className="num text-fg">{tpl(l.held, { years: row.years })}</span> },
    { key: "windows", header: l.cols.windows, align: "right", width: "5rem", render: (row) => <span className="num text-fg-3">{formatInteger(row.windows, lang)}</span> },
    { key: "higher", header: l.cols.higher, align: "right", width: "6.5rem", render: (row) => <span className="num text-fg">{pct(row.positiveShare, 0)}</span> },
    { key: "worst", header: l.cols.worst, align: "right", width: "5rem", render: (row) => signed(row.annualReturn.worst) },
    {
      key: "range",
      header: l.cols.range,
      align: "center",
      width: "7rem",
      render: (row) => (
        <Whisker
          estimate={row.annualReturn.median}
          low={row.annualReturn.p05}
          high={row.annualReturn.p95}
          base={0}
          min={low}
          max={high}
          width={88}
          label={tpl(l.rangeLabel, { years: row.years, low: pct(row.annualReturn.p05, 1, true), median: pct(row.annualReturn.median, 1, true), high: pct(row.annualReturn.p95, 1, true) })}
        />
      ),
    },
    { key: "median", header: l.cols.median, align: "right", width: "5rem", render: (row) => <span className="num text-fg">{pct(row.annualReturn.median, 1, true)}</span> },
    { key: "best", header: l.cols.best, align: "right", width: "5rem", render: (row) => signed(row.annualReturn.best) },
    { key: "fall", header: l.cols.fall, align: "right", width: "6rem", render: (row) => <span className="num">{pct(row.drawdown.median, 0)}</span> },
    { key: "worstFall", header: l.cols.worstFall, align: "right", width: "5.5rem", render: (row) => <span className="num">{pct(row.drawdown.worst, 0)}</span> },
  ];

  return (
    <Panel title={l.title} id="core">
      <div className="flex flex-wrap items-center justify-between gap-3 px-3 pt-3 pb-2">
        <p className="max-w-prose text-xs leading-5 text-fg-2">{l.lead}</p>
        <div className="flex items-center gap-2">
          <span aria-hidden className="col-head">
            {l.picker}
          </span>
          <Segmented label={l.pickerName} hideLabel size="sm" value={fund.symbol} options={funds.map((row) => ({ value: row.symbol, label: row.symbol }))} onChange={setSymbol} className="w-44" />
        </div>
      </div>
      <ScrollRegion label={l.caption}>
        <DataTable rows={fund.windows} columns={columns} rowKey={(row) => String(row.years)} caption={l.caption} minWidth="46rem" rowClassName={() => "text-fg-2"} className="overflow-x-visible!" />
      </ScrollRegion>
      <div className="space-y-1 border-t border-line px-3 py-2 text-xs leading-5">
        <p className="num text-fg-2">
          {tpl(l.since, { symbol: `${name(fund.symbol)} (${fund.symbol})`, year: fund.from.slice(0, 4), total: pct(fund.annualReturn, 1), span: fund.years.toFixed(1) })}{" "}
          {tpl(l.deepest, { depth: pct(drawdown.depth, 0), peak: drawdown.peak, trough: drawdown.trough })}{" "}
          {drawdown.recovered !== null && drawdown.sessionsToRecover !== null
            ? tpl(l.recovered, { date: drawdown.recovered, years: (drawdown.sessionsToRecover / 252).toFixed(1) })
            : l.notRecovered}
        </p>
        <p className="text-fg-3">{l.note}</p>
      </div>
    </Panel>
  );
}
