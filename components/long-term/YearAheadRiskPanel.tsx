"use client";

import { formatCorrelation, formatT, pct, yearSpan } from "@/components/lab/stats-format";
import { keepSymbols } from "@/components/lab/text";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { Panel } from "@/components/ui/Panel";
import { StatTile } from "@/components/ui/StatTile";
import { tpl } from "@/lib/format";
import type { RiskQuintile } from "@/lib/ml-research";

import { LONG_TERM } from "./data";

// A year ahead, by volatility (#risk): what the data does forecast over a long holding period. Trailing one-year
// volatility ranks the next year's, and the calm fifths fell far less often. Risk is neutral ink; the bars only repeat
// the number beside them. The panel sits in the narrow right column, as the lab's risk calibration does.

type SubperiodRow = (typeof LONG_TERM.risk.subperiods)[number];

function ShareBar({ value, max }: { value: number | null; max: number }) {
  return (
    <span aria-hidden className="relative inline-block h-1.5 w-8 bg-line-2 align-middle">
      <span className="absolute inset-y-0 left-0 bg-fg-3" style={{ width: `${(Math.max(value ?? 0, 0) / max) * 100}%` }} />
    </span>
  );
}

export function YearAheadRiskPanel() {
  const { t } = usePrefs();
  const l = t.longterm.risk;
  const risk = LONG_TERM.risk;
  const fall = pct(Math.abs(risk.deepDrawdown), 0);
  const loss = pct(Math.abs(risk.loss), 0);
  const quintileName = (q: number) => (q === 1 ? l.calmest : q === risk.quintiles.length ? l.wildest : tpl(l.q, { q }));
  const maxShare = Math.max(...risk.quintiles.map((row) => row.deepDrawdownShare ?? 0), 0.0001);

  const columns: DataTableColumn<RiskQuintile>[] = [
    { key: "q", header: l.cols.q, className: "whitespace-normal! pr-2!", render: (row) => <div className="py-1 break-keep">{quintileName(row.quintile)}</div> },
    { key: "median", header: l.cols.median, align: "right", width: "5.5rem", render: (row) => <span className="num">{pct(row.medianVolatility, 0)}</span> },
    {
      key: "fall",
      header: tpl(l.cols.fall, { threshold: fall }),
      align: "right",
      width: "6.5rem",
      render: (row) => (
        <span className="inline-flex items-center justify-end gap-2">
          <ShareBar value={row.deepDrawdownShare} max={maxShare} />
          <span className="num text-fg">{pct(row.deepDrawdownShare, 0)}</span>
        </span>
      ),
    },
    { key: "loss", header: tpl(l.cols.loss, { threshold: loss }), align: "right", width: "5.5rem", render: (row) => <span className="num">{pct(row.lossShare, 0)}</span> },
  ];

  const subperiodColumns: DataTableColumn<SubperiodRow>[] = [
    { key: "period", header: l.period, width: "5.75rem", render: (row) => <span className="num">{yearSpan(row.from, row.to)}</span> },
    ...risk.quintiles.map(
      (q, index): DataTableColumn<SubperiodRow> => ({
        key: `q${q.quintile}`,
        header: tpl(l.q, { q: q.quintile }),
        align: "right",
        render: (row) => <span className="num">{pct(row.deepDrawdownShare[index], 0)}</span>,
      }),
    ),
  ];

  return (
    <Panel title={l.title} id="risk">
      <p className="max-w-prose px-3 pt-3 pb-2 text-xs leading-5 text-fg-2">{tpl(l.lead, { from: risk.from, to: risk.to, days: risk.horizon })}</p>
      <div className="border-y border-line">
        <StatTile
          label={l.persistence}
          value={formatCorrelation(risk.persistence.mean)}
          sub={keepSymbols(tpl(l.persistenceSub, { min: formatCorrelation(risk.persistence.min), t: formatT(risk.persistence.t, 1), dates: risk.persistence.dates }))}
        />
      </div>
      <DataTable rows={risk.quintiles} columns={columns} rowKey={(row) => String(row.quintile)} caption={l.caption} rowClassName={() => "text-fg-2"} />

      <h3 className="col-head border-t border-line px-3 pt-3 pb-1">{tpl(l.bySubperiod, { threshold: fall })}</h3>
      <DataTable rows={risk.subperiods} columns={subperiodColumns} rowKey={(row) => row.from} caption={l.subperiodCaption} rowClassName={() => "text-fg-2"} />

      <div className="space-y-1 border-t border-line px-3 py-2 text-xs leading-5 text-fg-3">
        <p>{tpl(l.legend, { fall, loss })}</p>
        <p>{l.survivors}</p>
      </div>
    </Panel>
  );
}
