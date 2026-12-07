"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useMemo } from "react";

import { formatBeta, formatCorrelation, pct } from "@/components/lab/stats-format";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { Button, IconButton } from "@/components/ui/Button";
import { Panel, PanelMeta } from "@/components/ui/Panel";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/States";
import { StatTile } from "@/components/ui/StatTile";
import { useToast } from "@/components/ui/Toast";
import { useHistory } from "@/hooks/useApi";
import { useWatchlist } from "@/hooks/useWatchlist";
import { stockPath } from "@/lib/api-client";
import { DASH, tpl } from "@/lib/format";
import { BENCHMARK } from "@/lib/portfolio-analytics";
import { getSector, MAX_WATCHLIST } from "@/lib/universe";

import { basketRisk, quintileCounts, sectorCounts, STARTER_PER_SECTOR, STARTER_SIZE } from "./basket";
import { CANDIDATES_BY_SYMBOL } from "./data";

// Basket (#basket): a working set of constituents and how they moved together over the last year, held in equal
// amounts, computed with the portfolio page's own risk code. It is a way to look at names side by side: nothing here
// says what to buy, and every figure describes the past year only.

interface BasketPanelProps {
  basket: readonly string[];
  onRemove: (symbol: string) => void;
  onClear: () => void;
  onStarter: () => void;
}

export function BasketPanel({ basket, onRemove, onClear, onStarter }: BasketPanelProps) {
  const { t, lang } = usePrefs();
  const l = t.longterm.basket;
  const toast = useToast();
  const watchlist = useWatchlist();
  const symbols = useMemo(() => (basket.length > 0 ? [...basket, BENCHMARK] : []), [basket]);
  const history = useHistory(symbols, "1y");
  const risk = useMemo(() => (history.data && basket.length > 0 ? basketRisk(basket, history.data) : null), [history.data, basket]);
  const sectors = useMemo(() => sectorCounts(basket, CANDIDATES_BY_SYMBOL), [basket]);
  const fifths = useMemo(() => quintileCounts(basket, CANDIDATES_BY_SYMBOL), [basket]);

  const addAllToWatchlist = () => {
    let added = 0;
    let full = false;
    for (const symbol of basket) {
      const result = watchlist.add(symbol);
      if (result === "added") added += 1;
      if (result === "full") {
        full = true;
        break;
      }
    }
    toast.show({ message: full && added === 0 ? tpl(l.watchFull, { n: MAX_WATCHLIST }) : added === 0 ? l.watchedAll : tpl(l.watched, { n: added }) });
  };

  if (basket.length === 0) {
    return (
      <Panel title={l.title} id="basket">
        <EmptyState
          chips={[{ label: tpl(l.starter, { n: STARTER_SIZE, cap: STARTER_PER_SECTOR }), onSelect: onStarter }]}
          chipsLabel={l.starterLabel}
          hint={l.lead}
        >
          {l.empty}
        </EmptyState>
      </Panel>
    );
  }

  const report = risk?.report ?? null;
  const top = sectors[0];
  const several = (report?.symbols.length ?? 0) >= 2;

  return (
    <Panel title={l.title} id="basket" actions={<PanelMeta>{tpl(l.count, { n: basket.length, sectors: sectors.length })}</PanelMeta>}>
      <p className="px-3 pt-3 text-xs leading-5 text-fg-2">{l.lead}</p>
      <ul className="flex flex-wrap gap-1.5 px-3 py-2">
        {basket.map((symbol) => (
          <li key={symbol} className="inline-flex items-center rounded-xs border border-line-2 pl-2">
            <Link href={stockPath(symbol)} className="mono text-xs font-medium text-fg hover:underline">
              {symbol}
            </Link>
            <IconButton size="sm" label={tpl(l.remove, { symbol })} icon={<X aria-hidden className="size-3" strokeWidth={1.75} />} onClick={() => onRemove(symbol)} className="focus-visible:outline-offset-[-2px]" />
          </li>
        ))}
      </ul>

      {history.error && !history.data ? (
        <ErrorState error={history.error} title={l.failed} onRetry={() => void history.mutate()} compact />
      ) : report === null ? (
        <div role="status" aria-label={l.loading} className="border-t border-line">
          <SkeletonRows rows={3} />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-px border-y border-line bg-line">
            <StatTile label={l.stats.volatility} value={pct(report.volatility, 1)} sub={tpl(l.statsSub.volatility, { market: pct(risk?.marketVolatility, 1) })} />
            <StatTile label={l.stats.beta} value={formatBeta(report.beta)} />
            <StatTile label={l.stats.fall} value={pct(report.maxDrawdown?.depth, 1)} sub={l.statsSub.fall} />
            <StatTile label={l.stats.correlation} value={several ? formatCorrelation(report.correlation.average) : DASH} sub={l.statsSub.correlation} />
          </div>
          <div className="space-y-1 px-3 py-2 text-xs leading-5 text-fg-3">
            <p>{tpl(l.statsNote, { sessions: report.sessions })}</p>
            {several ? null : <p className="text-fg-2">{l.needTwo}</p>}
            {risk && risk.missing.length > 0 ? <p className="text-fg-2">{tpl(l.missing, { symbols: risk.missing.join(", ") })}</p> : null}
          </div>
        </>
      )}

      <h3 className="col-head border-t border-line px-3 pt-3 pb-1.5">{l.mixTitle}</h3>
      <ul className="grid grid-cols-5 gap-px border-y border-line bg-line">
        {fifths.map((count, index) => (
          <li key={index} className="flex flex-col items-center bg-panel px-1 py-1.5">
            <span className="col-head">{tpl(t.longterm.risk.q, { q: index + 1 })}</span>
            <span className={count > 0 ? "num text-fg" : "num text-fg-3"}>{count}</span>
          </li>
        ))}
      </ul>

      <div className="space-y-2 px-3 py-3 text-xs leading-5">
        {top ? <p className="text-fg-2">{tpl(l.sectorTop, { sector: getSector(top.sector)?.label[lang] ?? top.sector, share: pct(top.share, 0) })}</p> : null}
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={addAllToWatchlist} disabled={!watchlist.hydrated}>
            {l.watch}
          </Button>
          <Button size="sm" variant="ghost" onClick={onClear}>
            {l.clear}
          </Button>
        </div>
        <p className="text-fg-3">{l.disclaimer}</p>
      </div>
    </Panel>
  );
}
