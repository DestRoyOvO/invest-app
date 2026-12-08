"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useState, type ReactNode } from "react";

import { formatCorrelation, pct } from "@/components/lab/stats-format";
import { usePrefs } from "@/components/providers/PrefsProvider";
import { PanelCode } from "@/components/ui/Panel";
import { useToast } from "@/components/ui/Toast";
import { formatInteger, tpl } from "@/lib/format";
import { fundWindow, mlStatus } from "@/lib/ml-research";

import { AllocationPanel } from "./AllocationPanel";
import { BASKET_PARAM, basketQuery, MAX_BASKET, parseBasketParam, starterBasket, toggleSymbol } from "./basket";
import { BasketPanel } from "./BasketPanel";
import { CandidatesPanel } from "./CandidatesPanel";
import { CANDIDATE_SYMBOLS, LONG_TERM } from "./data";
import { FundWindowsPanel } from "./FundWindowsPanel";
import { YearAheadRiskPanel } from "./YearAheadRiskPanel";

// The long-term page (LT): what the data supports for someone who means to hold. An index fund's every holding period,
// how rough a year was by volatility, the constituents' risk profile and a basket to look at together. Column flow:
// the wide tables on the left, the risk evidence and the basket on the right; below xl one column in DOM order.

/** The holding length the headline finding quotes. */
const HEADLINE_YEARS = 10;

function Finding({ label, value, title, body, children }: { label: string; value: ReactNode; title: string; body: string; children?: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col bg-panel px-4 py-3">
      <span className="col-head">{label}</span>
      <span className="num mt-1 text-figure text-fg">{value}</span>
      <p className="mt-2 text-sm font-medium text-fg">{title}</p>
      <p className="mt-1 text-xs leading-5 text-fg-2">{body}</p>
      {children}
    </li>
  );
}

function LongTermHeader() {
  const { t, lang } = usePrefs();
  const l = t.longterm;
  const f = l.findings;
  const titleId = useId();
  const data = LONG_TERM;
  const fund = data.funds[0];
  const window = fund ? (fundWindow(fund, HEADLINE_YEARS) ?? fund.windows.at(-1) ?? null) : null;
  const risk = data.risk;
  const calm = risk.quintiles[0];
  const wild = risk.quintiles[risk.quintiles.length - 1];
  const threshold = pct(Math.abs(risk.deepDrawdown), 0);
  const status = mlStatus({ verdict: data.ranking.verdict, adopted: data.ranking.shown });

  return (
    <section aria-labelledby={titleId} className="bg-panel xl:col-span-2">
      <div className="px-4 pt-4 pb-3">
        <div className="flex items-center gap-2">
          <PanelCode code="LT" />
          <h1 id={titleId} className="text-lg font-medium text-fg">
            {l.title}
          </h1>
        </div>
        <p className="mt-1.5 max-w-3xl text-sm leading-6 text-fg-2">{l.intro}</p>
        <p className="num mt-1 text-xs text-fg-3">{tpl(l.provenance, { n: formatInteger(data.candidates.length, lang), asOf: data.asOf, hash: data.dataHash })}</p>
      </div>
      <h2 className="sr-only">{f.title}</h2>
      <ul className="grid gap-px border-t border-line bg-line sm:grid-cols-2 xl:grid-cols-4">
        {fund && window ? (
          <Finding
            label={tpl(f.index.label, { symbol: fund.symbol, years: window.years })}
            value={pct(window.positiveShare, 0)}
            title={f.index.title}
            body={tpl(f.index.body, {
              windows: formatInteger(window.windows, lang),
              years: window.years,
              from: fund.from.slice(0, 4),
              share: pct(window.positiveShare, 0),
              median: pct(window.annualReturn.median, 1, true),
              worst: pct(window.annualReturn.worst, 1, true),
            })}
          />
        ) : null}
        <Finding
          label={f.persistence.label}
          value={formatCorrelation(risk.persistence.mean)}
          title={f.persistence.title}
          body={tpl(f.persistence.body, { mean: formatCorrelation(risk.persistence.mean), min: formatCorrelation(risk.persistence.min), dates: risk.persistence.dates })}
        />
        <Finding
          label={tpl(f.drawdown.label, { threshold })}
          value={tpl(f.drawdown.value, { calm: pct(calm?.deepDrawdownShare, 0), wild: pct(wild?.deepDrawdownShare, 0) })}
          title={f.drawdown.title}
          body={tpl(f.drawdown.body, { threshold, calm: pct(calm?.deepDrawdownShare, 0), wild: pct(wild?.deepDrawdownShare, 0) })}
        />
        <Finding label={f.ranking.label} value={t.lab.ml.status[status]} title={f.ranking.title[status]} body={f.ranking.body[status]}>
          <Link href="/lab#ml" className="mt-2 self-start text-xs text-info hover:underline">
            {f.ranking.link}
          </Link>
        </Finding>
      </ul>
    </section>
  );
}

export function LongTermView() {
  const { t } = usePrefs();
  const toast = useToast();
  const params = useSearchParams();
  const fromUrl = params.get(BASKET_PARAM);
  const [basket, setBasket] = useState<string[]>(() => parseBasketParam(fromUrl, CANDIDATE_SYMBOLS));
  const [synced, setSynced] = useState(fromUrl);

  // A navigation to another /long-term link replaces the basket; the URL updates this view writes itself come back
  // equal to its own basket and change nothing (the screener keeps its address bar the same way).
  if (fromUrl !== synced) {
    setSynced(fromUrl);
    const next = parseBasketParam(fromUrl, CANDIDATE_SYMBOLS);
    if (next.join(",") !== basket.join(",")) setBasket(next);
  }

  useEffect(() => {
    const query = basketQuery(basket);
    if (query === window.location.search.replace(/^\?/, "")) return;
    window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
  }, [basket]);

  const full = t.longterm.candidates.full;
  const toggle = useCallback(
    (symbol: string) => {
      const next = toggleSymbol(basket, symbol);
      if (next.full) toast.show({ message: tpl(full, { n: MAX_BASKET }) });
      else setBasket(next.basket);
    },
    [basket, toast, full],
  );

  return (
    <div className="grid gap-px bg-line p-px xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <LongTermHeader />
      <div className="flex min-w-0 flex-col gap-px">
        <FundWindowsPanel />
        <CandidatesPanel basket={basket} onToggle={toggle} />
      </div>
      <div className="flex min-w-0 flex-col gap-px">
        <YearAheadRiskPanel />
        <AllocationPanel />
        <BasketPanel basket={basket} onRemove={toggle} onClear={() => setBasket([])} onStarter={() => setBasket(starterBasket(LONG_TERM.candidates))} />
      </div>
    </div>
  );
}
