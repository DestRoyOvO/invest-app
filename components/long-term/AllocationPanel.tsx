"use client";

import { useMemo } from "react";

import { pct } from "@/components/lab/stats-format";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { Panel } from "@/components/ui/Panel";
import { ErrorState, SkeletonRows } from "@/components/ui/States";
import { useHistory } from "@/hooks/useApi";
import { ALLOC_RULES, ALLOC_SLEEVES, ALLOC_SYMBOLS, currentTarget, missingSymbols, PAPER_START, paperRecord, type SleeveKey } from "@/lib/alloc-model";
import { DASH, formatDate, tpl } from "@/lib/format";
import { maxDrawdown } from "@/lib/risk";

interface SleeveRow {
  key: SleeveKey | "cash";
  symbol: string;
  votes: number | null;
  weight: number;
}

interface RecordRow {
  key: "model" | "benchmark";
  total: number;
  drawdown: number;
}

/** How many trend lookbacks vote on each sleeve. */
const VOTES = ALLOC_RULES.lookbacks.length;

/**
 * The monthly allocation experiment (lib/alloc-model.ts): this month's weights and the paper record since the rules
 * were frozen, next to 60/40. Labelled an experiment throughout: the model's earlier version failed its holdout test.
 */
export function AllocationPanel() {
  const { t, lang } = usePrefs();
  const a = t.longterm.alloc;
  const history = useHistory(ALLOC_SYMBOLS, "5y");
  const data = history.data;

  // With one fund's prices missing the weights of the others would be wrong, so nothing is computed from a partial answer.
  const missing = useMemo(() => (data ? missingSymbols(data.closes) : []), [data]);
  const { target, record } = useMemo(() => {
    if (!data || missing.length > 0) return { target: null, record: null };
    return { target: currentTarget(data.dates, data.closes), record: paperRecord(data.dates, data.closes) };
  }, [data, missing]);

  const pin = formatDate(PAPER_START, lang, "UTC");
  let body;
  if (!data && !history.error) {
    body = <SkeletonRows rows={6} />;
  } else if (!data || missing.length > 0) {
    body = <ErrorState error={history.error ?? new Error(tpl(a.missing, { symbols: missing.join(", ") }))} title={a.error} onRetry={() => void history.mutate()} compact />;
  } else {
    const rows: SleeveRow[] = target
      ? [
          ...ALLOC_SLEEVES.map((s) => ({ key: s.key, symbol: s.symbol, votes: target.votes[s.symbol] ?? null, weight: target.weights[s.symbol] ?? 0 })),
          { key: "cash" as const, symbol: "BIL", votes: null, weight: target.cash },
        ]
      : [];
    const columns: DataTableColumn<SleeveRow>[] = [
      { key: "sleeve", header: a.cols.sleeve, render: (r) => <span className="text-fg">{r.key === "cash" ? a.cash : a.names[r.key]}</span> },
      { key: "etf", header: a.cols.etf, width: "4rem", render: (r) => <span className="mono text-fg-2">{r.symbol}</span> },
      {
        key: "votes",
        header: a.cols.votes,
        align: "right",
        width: "6.5rem",
        render: (r) => <span className="num text-fg-3">{r.votes === null ? DASH : tpl(a.votes, { n: String(Math.round(r.votes * VOTES)), total: String(VOTES) })}</span>,
      },
      { key: "weight", header: a.cols.weight, align: "right", width: "5rem", render: (r) => <span className={r.weight > 0 ? "num text-fg" : "num text-fg-3"}>{pct(r.weight, 1)}</span> },
    ];
    const points = record?.points ?? [];
    const recordRows: RecordRow[] =
      points.length > 1
        ? [
            { key: "model", total: points.at(-1)!.model - 1, drawdown: maxDrawdown(points.map((p) => p.model))?.depth ?? 0 },
            { key: "benchmark", total: points.at(-1)!.benchmark - 1, drawdown: maxDrawdown(points.map((p) => p.benchmark))?.depth ?? 0 },
          ]
        : [];
    const recordColumns: DataTableColumn<RecordRow>[] = [
      { key: "line", header: a.recordCols.line, render: (r) => <span className="text-fg">{r.key === "model" ? a.model : a.benchmark}</span> },
      { key: "total", header: a.recordCols.total, align: "right", width: "6rem", render: (r) => <span className="num text-fg">{pct(r.total, 1, true)}</span> },
      { key: "drawdown", header: a.recordCols.drawdown, align: "right", width: "7rem", render: (r) => <span className="num text-fg-2">{pct(r.drawdown, 1)}</span> },
    ];
    body = (
      <>
        {target ? (
          <>
            <p className="px-3 pt-2.5 text-xs text-fg-2">{tpl(a.month, { date: formatDate(target.date, lang, "UTC") })}</p>
            <DataTable rows={rows} columns={columns} rowKey={(r) => r.key} caption={a.monthCaption} />
          </>
        ) : null}
        {recordRows.length > 0 && record?.start != null ? (
          <>
            <p className="border-t border-line px-3 pt-2.5 text-xs text-fg-2">{tpl(a.record, { date: formatDate(record.start, lang, "UTC") })}</p>
            <DataTable rows={recordRows} columns={recordColumns} rowKey={(r) => r.key} caption={a.recordCaption} />
          </>
        ) : (
          <p className="border-t border-line px-3 py-2.5 text-xs text-fg-2">{tpl(a.noRecord, { pin })}</p>
        )}
      </>
    );
  }

  return (
    <Panel title={a.title} id="allocation">
      <div className="space-y-1.5 border-b border-line px-3 py-2.5 text-xs leading-5 text-fg-2">
        <p>{a.lead}</p>
        <p className="text-warn">{tpl(a.evidence, { pin })}</p>
      </div>
      {body}
      <p className="border-t border-line px-3 py-2 text-xs text-fg-3">{a.disclaimer}</p>
    </Panel>
  );
}
