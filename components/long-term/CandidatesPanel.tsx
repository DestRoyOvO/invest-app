"use client";

import { Check, Plus } from "lucide-react";
import { useMemo, useState } from "react";

import { formatBeta, joinValues, pct } from "@/components/lab/stats-format";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { IconButton } from "@/components/ui/Button";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { Panel, PanelMeta } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { Select } from "@/components/ui/Select";
import { EmptyState } from "@/components/ui/States";
import { stockPath } from "@/lib/api-client";
import { cn } from "@/lib/cn";
import { tpl } from "@/lib/format";
import type { LongTermCandidate } from "@/lib/ml-research";
import { displayName } from "@/lib/names-zh";
import { getSector, SECTORS } from "@/lib/universe";

import { LONG_TERM } from "./data";

// Risk profile of the constituents (#constituents): today's S&P 500 members by the volatility of their last year, one
// fifth at a time. It describes risk and says so; the ranking model's percentile appears only when the ranking was
// adopted. Each row opens the quote and ends in one button that adds the name to the basket or takes it out.

type FifthFilter = "all" | "1" | "2" | "3" | "4" | "5";

interface CandidatesPanelProps {
  basket: readonly string[];
  onToggle: (symbol: string) => void;
}

export function CandidatesPanel({ basket, onToggle }: CandidatesPanelProps) {
  const { t, lang } = usePrefs();
  const l = t.longterm.candidates;
  const data = LONG_TERM;
  const [fifth, setFifth] = useState<FifthFilter>("1");
  const [sector, setSector] = useState("all");
  const inBasket = useMemo(() => new Set(basket), [basket]);

  const rows = useMemo(
    () => data.candidates.filter((row) => (fifth === "all" || row.quintile === Number(fifth)) && (sector === "all" || row.sector === sector)),
    [data, fifth, sector],
  );
  const sectorLabel = (key: string) => getSector(key)?.label[lang] ?? key;
  const percent = (value: number | null) => <span className="num">{pct(value, 0)}</span>;

  const columns: DataTableColumn<LongTermCandidate>[] = [
    { key: "symbol", header: l.cols.symbol, width: "5rem", sortValue: (row) => row.symbol, render: (row) => <span className="mono font-medium text-fg">{row.symbol}</span> },
    {
      key: "name",
      header: l.cols.name,
      sortValue: (row) => displayName(row.symbol, row.name, lang) ?? row.name,
      render: (row) => (
        <span className="block truncate" title={row.name}>
          {displayName(row.symbol, row.name, lang) ?? row.name}
        </span>
      ),
    },
    {
      key: "sector",
      header: l.cols.sector,
      width: "8.5rem",
      hideBelowContainer: "3xl",
      sortValue: (row) => sectorLabel(row.sector),
      render: (row) => (
        <span className="block truncate" title={sectorLabel(row.sector)}>
          {sectorLabel(row.sector)}
        </span>
      ),
    },
    // The fifth is the same in every row once one fifth is picked, so the column only shows with all of them.
    ...(fifth === "all"
      ? [
          {
            key: "fifth",
            header: l.cols.fifth,
            align: "right",
            width: "3.5rem",
            sortValue: (row) => row.quintile,
            firstSort: "asc",
            render: (row) => <span className="num">{tpl(t.longterm.risk.q, { q: row.quintile })}</span>,
          } satisfies DataTableColumn<LongTermCandidate>,
        ]
      : []),
    { key: "volatility", header: l.cols.volatility, align: "right", width: "6.5rem", sortValue: (row) => row.volatility, firstSort: "asc", render: (row) => <span className="num text-fg">{pct(row.volatility, 0)}</span> },
    { key: "forecast", header: l.cols.forecast, align: "right", width: "6.5rem", hideBelowContainer: "2xl", sortValue: (row) => row.forecastVolatility, firstSort: "asc", render: (row) => percent(row.forecastVolatility) },
    { key: "beta", header: l.cols.beta, align: "right", width: "4.5rem", hideBelowContainer: "md", sortValue: (row) => row.beta, firstSort: "asc", render: (row) => <span className="num">{formatBeta(row.beta)}</span> },
    { key: "fall", header: l.cols.fall, align: "right", width: "7.5rem", hideBelowContainer: "xl", sortValue: (row) => row.maxDrawdown, render: (row) => percent(row.maxDrawdown) },
    ...(data.ranking.shown
      ? [
          {
            key: "percentile",
            header: l.cols.percentile,
            align: "right",
            width: "6rem",
            sortValue: (row) => row.percentile,
            render: (row) => <span className="num">{row.percentile === undefined ? "" : Math.round(row.percentile)}</span>,
          } satisfies DataTableColumn<LongTermCandidate>,
        ]
      : []),
    // Always visible, unlike hover-only row actions: a name already in the basket has to show that it is.
    {
      key: "basket",
      header: <span className="sr-only">{l.cols.basket}</span>,
      align: "right",
      width: "3rem",
      className: "px-1!",
      render: (row) => {
        const active = inBasket.has(row.symbol);
        const Icon = active ? Check : Plus;
        return (
          <IconButton
            size="sm"
            active={active}
            aria-pressed={active}
            label={tpl(active ? l.remove : l.add, { symbol: row.symbol })}
            icon={<Icon aria-hidden className={cn("size-3.5", active ? "" : "text-fg-2")} strokeWidth={1.75} />}
            onClick={() => onToggle(row.symbol)}
            className="focus-visible:outline-offset-[-2px]"
          />
        );
      },
    },
  ];

  const fifths: Array<{ value: FifthFilter; label: string }> = [
    { value: "all", label: l.all },
    ...data.risk.quintiles.map((row) => ({ value: String(row.quintile) as FifthFilter, label: tpl(t.longterm.risk.q, { q: row.quintile }) })),
  ];

  return (
    <Panel title={l.title} id="constituents" actions={<PanelMeta>{tpl(l.count, { shown: rows.length, total: data.candidates.length })}</PanelMeta>}>
      <p className="max-w-prose px-3 pt-3 text-xs leading-5 text-fg-2">{tpl(l.lead, { asOf: data.asOf })}</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2">
        <div className="flex items-center gap-2">
          <span aria-hidden className="col-head">
            {l.fifth}
          </span>
          <Segmented label={l.fifthName} hideLabel size="sm" value={fifth} options={fifths} onChange={setFifth} className="w-72 max-w-full" />
        </div>
        <label className="flex items-center gap-2">
          <span className="col-head">{l.sector}</span>
          <Select size="sm" value={sector} onChange={(event) => setSector(event.target.value)} className="w-52">
            <option value="all">{l.allSectors}</option>
            {SECTORS.map((def) => (
              <option key={def.key} value={def.key}>
                {def.label[lang]}
              </option>
            ))}
          </Select>
        </label>
      </div>
      <DataTable
        rows={rows}
        columns={columns}
        rowKey={(row) => row.symbol}
        caption={l.caption}
        defaultSort={{ key: "volatility", direction: "asc" }}
        rowHref={(row) => stockPath(row.symbol)}
        rowClassName={() => "text-fg-2"}
        stickyHeader
        maxHeight="min(70vh, 720px)"
        minWidth="22rem"
        empty={<EmptyState>{l.empty}</EmptyState>}
      />
      <p className="num border-t border-line px-3 py-2 text-xs leading-5 text-fg-3">
        {tpl(l.legend, {
          bounds: joinValues(
            data.quintileBounds.map((value) => pct(value, 0)),
            lang,
          ),
        })}
      </p>
    </Panel>
  );
}
