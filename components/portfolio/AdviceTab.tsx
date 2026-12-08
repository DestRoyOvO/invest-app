"use client";

import { AlertTriangle, CheckCircle2, Sparkles } from "lucide-react";

import { usePrefs } from "@/components/providers/PrefsProvider";
import { useUi } from "@/components/providers/UiProvider";
import { Button } from "@/components/ui/Button";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { withTrueMinus } from "@/components/ui/Delta";
import { stockPath } from "@/lib/api-client";
import { DASH, formatRatio, formatSigned, tpl } from "@/lib/format";
import { ADVICE_RULES, portfolioAdvice, type AdviceCheck, type PositionAdvice } from "@/lib/portfolio-advice";
import type { RiskReport } from "@/lib/portfolio-analytics";
import { CHAT_LIMITS } from "@/lib/server/ai-schemas";
import type { Quote } from "@/types/api";

interface AdviceTabProps {
  report: RiskReport;
  quotes: ReadonlyMap<string, Quote>;
}

/**
 * What the holdings' measured risk suggests doing: fixed-threshold checks (lib/portfolio-advice.ts), an equal-risk
 * rebalance list and, for single stocks, how often stocks as volatile fell 30% within a year. A button hands the same
 * facts to the AI assistant to explain; the assistant explains, it does not produce the advice.
 */
export function AdviceTab({ report, quotes }: AdviceTabProps) {
  const { t, lang } = usePrefs();
  const { openChat } = useUi();
  const a = t.port.advice;
  const advice = portfolioAdvice(report, (symbol) => quotes.get(symbol)?.quoteType === "EQUITY");
  const pct = (v: number | null, digits = 1) => withTrueMinus(formatRatio(v, { digits }));
  const band = pct(ADVICE_RULES.rebalanceBand, 0);

  const sentence = (c: AdviceCheck): string => {
    switch (c.kind) {
      case "weight":
        return tpl(a.checks.weight, { symbol: c.symbol, weight: pct(c.weight, 0), limit: pct(ADVICE_RULES.maxWeight, 0) });
      case "riskShare":
        return tpl(a.checks.riskShare, { symbol: c.symbol, risk: pct(c.riskShare, 0), weight: pct(c.weight, 0) });
      case "pair":
        return tpl(a.checks.pair, { a: c.a, b: c.b, r: c.r.toFixed(2), weight: pct(c.weight, 0) });
      case "beta":
        return tpl(a.checks.beta, { beta: c.beta.toFixed(2), move: pct(c.beta * 0.1, 0) });
      case "volatility":
        return tpl(a.checks.volatility, { vol: pct(c.volatility, 0), limit: pct(ADVICE_RULES.maxVolatility, 0) });
      case "effective":
        return tpl(a.checks.effective, { n: c.effective.toFixed(1), m: String(c.positions) });
      case "deepDrawdown":
        return tpl(a.checks.deepDrawdown, { chance: pct(c.chance, 0) });
    }
  };
  const actionLabel = (p: PositionAdvice) => (p.action === "trim" ? a.trim : p.action === "add" ? a.add : a.hold);

  const askAi = () => {
    const lines = [
      ...advice.checks.map(sentence),
      ...advice.rebalance.map((p) => `${p.symbol} ${actionLabel(p)} ${withTrueMinus(formatSigned((p.delta ?? 0) * 100, 1, lang))} pts`),
    ];
    const facts = (lines.length > 0 ? lines : [a.allClear]).join(" ");
    const budget = CHAT_LIMITS.maxMessageChars - a.aiPrompt.length;
    openChat(tpl(a.aiPrompt, { facts: facts.length > budget ? `${facts.slice(0, budget - 1)}…` : facts }));
  };

  const columns: DataTableColumn<PositionAdvice>[] = [
    { key: "symbol", header: t.columns.symbol, width: "5.5rem", sortValue: (p) => p.symbol, render: (p) => <span className="mono font-medium text-fg">{p.symbol}</span> },
    { key: "weight", header: t.port.risk.weight, align: "right", width: "5.5rem", sortValue: (p) => p.weight, render: (p) => <span className="num text-fg">{pct(p.weight)}</span> },
    { key: "target", header: a.target, align: "right", width: "7rem", sortValue: (p) => p.equalRiskWeight, render: (p) => <span className="num text-fg-2">{pct(p.equalRiskWeight)}</span> },
    {
      key: "change",
      header: a.change,
      align: "right",
      width: "8rem",
      sortValue: (p) => p.delta,
      render: (p) => <span className="num text-fg-2">{p.delta === null ? DASH : withTrueMinus(formatSigned(p.delta * 100, 1, lang))}</span>,
    },
    {
      key: "amount",
      header: a.amount,
      align: "right",
      width: "7rem",
      hideBelow: "sm",
      sortValue: (p) => p.deltaAmount,
      render: (p) => <span className="num text-fg-2">{p.deltaAmount === null ? DASH : withTrueMinus(formatSigned(p.deltaAmount, 0, lang))}</span>,
    },
    {
      key: "action",
      header: a.action,
      width: "4.5rem",
      sortValue: (p) => p.action,
      render: (p) => <span className={p.action === "trim" ? "text-warn" : p.action === "add" ? "text-info" : "text-fg-3"}>{actionLabel(p)}</span>,
    },
    {
      key: "year",
      header: a.yearRisk,
      align: "right",
      width: "9rem",
      hideBelow: "md",
      sortValue: (p) => p.deepDrawdownChance,
      render: (p) => <span className="num text-fg-2">{pct(p.deepDrawdownChance, 0)}</span>,
    },
  ];

  return (
    <div>
      <section aria-label={a.checksTitle} className="border-b border-line px-3 py-2.5">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wide text-fg-3">{a.checksTitle}</h2>
          <Button size="sm" onClick={askAi}>
            <Sparkles aria-hidden className="size-3.5" strokeWidth={1.75} />
            {a.askAi}
          </Button>
        </div>
        {advice.checks.length === 0 ? (
          <p className="flex items-start gap-2 text-sm text-fg">
            <CheckCircle2 aria-hidden className="mt-0.5 size-4 shrink-0 text-fg-3" strokeWidth={1.75} />
            {a.allClear}
          </p>
        ) : (
          <ul className="space-y-1.5">
            {advice.checks.map((c, i) => (
              <li key={`${c.kind}-${i}`} className="flex items-start gap-2 text-sm text-fg">
                <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" strokeWidth={1.75} />
                <span>{sentence(c)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-label={a.rebalanceTitle}>
        <div className="px-3 pt-2.5">
          <h2 className="text-xs font-medium uppercase tracking-wide text-fg-3">{a.rebalanceTitle}</h2>
          <p className="mt-1 text-xs text-fg-2">{tpl(a.rebalanceLead, { band })}</p>
          {advice.rebalance.length === 0 ? <p className="mt-1 text-sm text-fg">{tpl(a.noRebalance, { band })}</p> : null}
        </div>
        <DataTable
          rows={advice.positions}
          columns={columns}
          rowKey={(p) => p.symbol}
          caption={a.tableCaption}
          defaultSort={{ key: "change", direction: "asc" }}
          rowHref={(p) => stockPath(p.symbol)}
        />
      </section>
      <div className="space-y-1 border-t border-line px-3 py-2 text-xs text-fg-3">
        <p>{a.yearRiskNote}</p>
        <p>{a.note}</p>
      </div>
    </div>
  );
}
