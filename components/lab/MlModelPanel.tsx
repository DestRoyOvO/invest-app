"use client";

import type { ReactNode } from "react";

import { usePrefs } from "@/components/providers/PrefsProvider";
import { Badge } from "@/components/ui/Badge";
import { DataTable, type DataTableColumn } from "@/components/ui/DataTable";
import { Panel } from "@/components/ui/Panel";
import { DASH, tpl } from "@/lib/format";
import type { Messages } from "@/lib/i18n/messages";
import { ML_MODELS, mlResult, mlStatus, type MlModelKey, type MlResult } from "@/lib/ml-research";

import { ML_RESEARCH } from "./data";
import { SignChips, signText } from "./FactorTestsPanel";
import { ScrollRegion } from "./ScrollRegion";
import { formatCorrelation, formatIc, formatP, formatT, joinList, pct, yearSpan } from "./stats-format";

// ML ranking model (#ml): the out-of-sample IC of three ranking models at each horizon, the adoption rule condition by
// condition, and, when the ranking met the rule on a universe of today's index members only, why it is not adopted.
// Research statistics are neutral ink, as everywhere in the lab: a verdict is words, never a color.

interface ModelRow {
  model: MlModelKey;
  results: MlResult[];
}

interface RuleRow {
  key: string;
  condition: string;
  evidence: ReactNode;
  /** Null: not evaluated. */
  holds: boolean | null;
}

/** Four horizons share the wide column, so the statistics under the IC take two short lines instead of one long one. */
function IcCell({ result, t }: { result: MlResult; t: Messages }) {
  const l = t.lab.ml;
  return (
    <div className="py-1.5">
      <div className="flex items-center justify-end gap-2">
        <span className="num text-fg">{formatIc(result.ic)}</span>
        <SignChips signs={result.signs} label={tpl(t.lab.factors.signs, { signs: result.signs.map(signText).join(" ") })} />
      </div>
      <div className="num mt-0.5 text-micro text-fg-3">{tpl(l.cell, { t: formatT(result.t), nw: formatT(result.allDates.t) })}</div>
      <div className="num text-micro text-fg-3">{tpl(l.cellHolm, { holm: formatP(result.holmP) })}</div>
    </div>
  );
}

export function MlModelPanel() {
  const { t, lang } = usePrefs();
  const l = t.lab.ml;
  const research = ML_RESEARCH;
  const { primary, design, diagnostics } = research;
  const status = mlStatus(primary);
  const main = design.windows.main;
  const primaryRow = mlResult(research, primary.model, primary.days);
  const holdout = primaryRow?.holdout ?? null;
  const members = design.stocksPerDate.members.median;
  const periods = joinList(
    design.windows.subperiods.map((p) => yearSpan(p.from, p.to)),
    lang,
  );

  const rows: ModelRow[] = ML_MODELS.map((model) => ({ model, results: research.results.filter((row) => row.model === model) }));
  const columns: DataTableColumn<ModelRow>[] = [
    {
      key: "model",
      header: l.model,
      width: "10rem",
      className: "whitespace-normal!",
      render: (row) => (
        <div className="py-1.5">
          <div className="text-fg">{l.names[row.model]}</div>
          <div className="text-micro text-fg-3">{tpl(l.defs[row.model], { seeds: research.model.settings.lgbm.seeds.length })}</div>
        </div>
      ),
    },
    ...design.horizons.map(
      (days): DataTableColumn<ModelRow> => ({
        key: `h${days}`,
        header: tpl(t.lab.factors.horizon, { days }),
        align: "right",
        width: "10rem",
        render: (row) => {
          const result = row.results.find((r) => r.days === days);
          return result ? <IcCell result={result} t={t} /> : DASH;
        },
      }),
    ),
  ];

  const rule: RuleRow[] = [
    {
      key: "significant",
      condition: tpl(l.conditions.significant, { model: l.names[primary.model], days: primary.days, alpha: primary.alpha }),
      evidence: tpl(l.evidence.significant, { ic: formatIc(primaryRow?.ic), t: formatT(primaryRow?.t), p: formatP(primaryRow?.p) }),
      holds: primary.conditions.significant,
    },
    {
      key: "sameSign",
      condition: l.conditions.sameSign,
      evidence: primaryRow ? <SignChips signs={primaryRow.signs} label={tpl(t.lab.factors.signs, { signs: primaryRow.signs.map(signText).join(" ") })} /> : DASH,
      holds: primary.conditions.sameSignEverySubperiod,
    },
    {
      key: "baseline",
      condition: l.conditions.baseline,
      evidence: tpl(l.evidence.baseline, { difference: formatIc(primary.versusBaseline.difference), t: formatT(primary.versusBaseline.t) }),
      holds: primary.conditions.notBelowComposite,
    },
    {
      key: "holdout",
      condition: l.conditions.holdout,
      evidence: holdout ? tpl(l.evidence.holdout, { ic: formatIc(holdout.ic), dates: holdout.dates, from: design.windows.holdout.from }) : l.evidence.holdoutBlind,
      holds: primary.conditions.holdoutPositive,
    },
    {
      key: "universe",
      condition: l.conditions.universe,
      evidence: primary.pointInTimeUniverse ? l.evidence.universePit : l.evidence.universe,
      holds: primary.pointInTimeUniverse,
    },
  ];
  const ruleColumns: DataTableColumn<RuleRow>[] = [
    { key: "condition", header: l.cols.condition, className: "whitespace-normal!", render: (row) => <div className="py-1.5 text-fg">{row.condition}</div> },
    { key: "evidence", header: l.cols.evidence, width: "15rem", className: "whitespace-normal!", render: (row) => <div className="num py-1.5">{row.evidence}</div> },
    {
      key: "holds",
      header: l.cols.holds,
      align: "right",
      width: "4.5rem",
      render: (row) => <span className={row.holds ? "text-fg" : "text-fg-2"}>{row.holds === null ? DASH : row.holds ? l.yes : l.no}</span>,
    },
  ];

  const tilt = (feature: string) => diagnostics.tilt.find((row) => row.feature === feature)?.correlation;
  const basket = research.basket.main;
  const power = research.power.find((row) => row.days === primary.days) ?? null;
  const tests = research.results.length - 1;

  return (
    <Panel title={l.title} id="ml" actions={<Badge>{l.status[status]}</Badge>}>
      <p className="max-w-prose px-3 pt-3 pb-2 text-xs leading-5 text-fg-2">
        {tpl(l.lead, { features: research.model.features.length, from: main.from, to: main.to, n: members })}
      </p>
      <ScrollRegion label={l.caption}>
        <DataTable rows={rows} columns={columns} rowKey={(row) => row.model} caption={l.caption} minWidth="50rem" className="overflow-x-visible!" />
      </ScrollRegion>

      <h3 className="col-head border-t border-line px-3 pt-3 pb-1">{l.ruleTitle}</h3>
      <ScrollRegion label={l.ruleCaption}>
        <DataTable rows={rule} columns={ruleColumns} rowKey={(row) => row.key} caption={l.ruleCaption} minWidth="34rem" rowClassName={() => "text-fg-2"} className="overflow-x-visible!" />
      </ScrollRegion>
      {/* When each condition was set, in words, written by hand from the change log of research/config.json:
          lib/ml-research.test.ts fails when that log changes, which is when to read the sentence again. */}
      <p className="max-w-prose px-3 pt-2 pb-3 text-xs leading-5 text-fg-2">{l.ruleNote}</p>

      <div className="space-y-2 border-t border-line px-3 py-3 text-xs leading-5 text-fg-2">
        {status === "recorded" ? (
          <>
            <h3 className="text-sm font-medium text-fg">{l.whyTitle}</h3>
            <ul className="max-w-prose list-disc space-y-1.5 pl-4 marker:text-fg-3">
              <li>{tpl(l.why.hindsight, { members: formatIc(diagnostics.universes.members.ic), listed: formatIc(diagnostics.universes.listed.ic) })}</li>
              <li>{tpl(l.why.survivors, { vol: formatCorrelation(tilt("vol_252")), high: formatCorrelation(tilt("high52")) })}</li>
              <li>
                {tpl(l.why.basket, {
                  size: basket.lgbm.size,
                  excess: pct(basket.lgbm.excess.annual, 1),
                  lo: pct(basket.lgbm.excess.annualInterval?.[0], 1),
                  hi: pct(basket.lgbm.excess.annualInterval?.[1], 1),
                  baseline: pct(Math.abs(basket.composite.excess.annual ?? 0), 1),
                })}
              </li>
              <li>{l.why.next}</li>
            </ul>
          </>
        ) : (
          <p className="max-w-prose">
            {status === "adopted"
              ? l.adoptedNote
              : status === "inverse"
                ? l.inverseNote
                : tpl(l.notMetNote, { dates: primaryRow?.dates ?? 0, mde: power?.minimumDetectableIc?.toFixed(3) ?? DASH })}
          </p>
        )}
      </div>

      <div className="space-y-1 border-t border-line px-3 py-2 text-xs">
        <p className="text-fg-3">{tpl(l.legend, { tests, periods })}</p>
        <p className="mono text-fg-3">
          {tpl(l.provenance, { name: research.model.name, version: research.model.version, data: research.data.hash, config: research.config.hash })}
        </p>
      </div>
    </Panel>
  );
}
