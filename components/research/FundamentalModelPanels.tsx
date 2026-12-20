import { impliedGrowthView } from '@/lib/research/implied-growth';
import { dcfReverseAgreement } from '@/lib/research/valuation-calibration';
import type { TranslateFn } from '@/lib/i18n/translate';
import Link from 'next/link';
import { modelConditionState, modelIsPublishable } from '@/lib/research/coverage-state';
import { createFormatters, type Formatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { etiquetaTipoEvento, etiquetaValor } from '@/lib/labels';
import { sourceDisplay } from '@/lib/research/source-display';
import { metricLabel } from '@/lib/research/metric-labels';
import { isModelCurrency } from '@/lib/research/model-valuation-currency';
import { hasMarketSummary, hasModelPanel } from '@/lib/research/model-readiness';
import { modelUnvaluedCauseKeys, scenarioValuationCause } from '@/lib/research/valuation-blockers';
import { displayProbabilitiesPercent } from '@/lib/research/scenario-probabilities';
import { financialFormula } from '@/lib/research/financial-display';
import { frameworkLabel, frameworkTerm } from '@/lib/research/framework-terms';
import { expectationMetricLabel, reviewStatusLabel } from '@/lib/research/expectation-labels';
import { ExpectationsList, type ExpectationRow } from '@/components/research/ExpectationsList';
import { BarChart3, BrainCircuit, GitBranch, Info } from 'lucide-react';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import { MutationForm } from '@/components/forms/MutationForm';
import { JournalFilingSelect } from '@/components/research/JournalFilingSelect';
import ScenarioAssumptions from '@/components/research/ScenarioAssumptions';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { describeFairValue, describeTrade, type JournalTrade } from '@/lib/research/journal-trade';
import {
  createResearchDecision,
  linkResearchDecisionTrade,
  recordResearchDecisionOutcome,
  reviewResearchExpectations,
  type ResearchAlert,
  type ResearchDecisionJournalEntry,
  type ResearchExpectationReview,
  type ResearchLongTermModel,
} from '@/lib/actions/research.actions';
import { safeHttpUrl } from '@/lib/safe-http-url';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
/** Fallback español sin RequestScope (tests y render directo). */
const esT: TiFn = t;
const esFormat = createFormatters('es');

function compactNumber(value: number | null | undefined, fmt: Formatters = esFormat) {
  if (value == null || !Number.isFinite(value)) return fmt.na;
  return fmt.formatCompact(value, { maximumFractionDigits: 1 });
}

function percentage(value: number | null | undefined, fmt: Formatters = esFormat) {
  return value == null || !Number.isFinite(value) ? fmt.na : fmt.formatPercent(value);
}

/** El WACC solo se muestra con base documentada (CalculatedMetric u
 *  InferredInput). El valor `model_policy` es un supuesto de vista previa sin
 *  fuente: se muestra N/D, nunca una cifra sin base (regla OFICIAL/INFERIDO). */
function waccHasSource(wacc: { source_type: string } | null | undefined) {
  return wacc != null && wacc.source_type !== 'model_policy';
}

function waccDisplay(wacc: { value: number | null; source_type: string } | null | undefined, fmt: Formatters = esFormat) {
  if (!waccHasSource(wacc)) return fmt.na;
  return percentage(wacc?.value, fmt);
}

/** Un margen FCF proyectado fuera de [-100 %, 100 %] no es una proporción
 *  interpretable: con ingresos casi nulos (empresa pre-ingresos) el
 *  porcentaje explota (-1546 % visto en prod) y el FCF derivado
 *  (margen × ingresos) arrastra la misma explosión. Regla de veracidad:
 *  N/D con aviso, nunca una cifra absurda (misma política que el WACC
 *  sin fuente). */
function fcfMarginSane(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value) && Math.abs(value) <= 1;
}

function fcfMarginDisplay(value: number | null | undefined, fmt: Formatters = esFormat) {
  return fcfMarginSane(value) ? fmt.formatPercent(value) : fmt.na;
}

/** Frases «what must be true» en español (F24). El backend las genera en
 *  inglés, pero cada condición trae id + valor estructurados: se redacta la
 *  prosa en la UI. Id desconocido: se muestra la frase original, nunca se
 *  oculta una condición. */
function conditionInSpanish(
  item: { id: string; condition: string; value?: number | null; comparison?: number | null },
  bindingConstraint: string | null | undefined,
  waccHasSource = true,
  ti: TiFn = esT,
  fmt: Formatters = esFormat,
  locale: Locale = 'es',
): string {
  const pct = (v: number | null | undefined) =>
    v == null || !Number.isFinite(v) ? ti('research.model.na') : fmt.formatPercent(v);
  switch (item.id) {
    case 'revenue_growth':
      return ti('research.model.cond.revenueGrowth', { pct: pct(item.value) });
    case 'fcf_margin':
      return ti('research.model.cond.fcfMargin', { pct: pct(item.value) });
    case 'roic_above_wacc':
      return ti('research.model.cond.roicAboveWacc', { roic: pct(item.value), wacc: waccHasSource ? pct(item.comparison) : ti('research.model.cond.waccNoSource') });
    case 'price_expectations':
      return ti('research.model.cond.priceExpectations', { pct: pct(item.value), margin: item.comparison != null ? ti('research.model.cond.priceExpectationsMargin', { pct: pct(item.comparison) }) : '' });
    case 'share_count':
      return ti('research.model.cond.shareCount', { pct: pct(item.value) });
    case 'competitive_position':
      return ti('research.model.cond.competitivePosition');
    case 'binding_constraint':
      return ti('research.model.cond.bindingConstraint', { constraint: bindingConstraint ? metricLabel(bindingConstraint, locale) : ti('research.model.unknownConstraint') });
    default:
      return item.condition;
  }
}


/** F24: la vista del modelo se presenta en español. Los ids tecnicos
 *  (organic_growth, PREVIEW_ONLY, nombres de drivers/KPIs) se quedan como
 *  estan; lo que se traduce son etiquetas y prosa de presentacion. Los
 *  mapas tienen fallback al texto original: nunca se oculta informacion. */
const SCENARIO_LABELS: Record<string, TranslationKey> = { bear: 'research.model.scenarioName.bear', base: 'research.model.scenarioName.base', bull: 'research.model.scenarioName.bull' };
const QUALITY_LABELS: Record<string, TranslationKey> = { high: 'research.model.quality.high', medium: 'research.model.quality.medium', unknown: 'research.model.na' };
const VERDICT_LABELS: Record<string, TranslationKey> = {
  unknown: 'research.model.na',
  reasonable: 'research.model.verdict.reasonable',
  aggressive_but_possible: 'research.model.verdict.aggressive',
  unrealistic_without_new_evidence: 'research.model.verdict.unrealistic',
};
const IMPACT_LABELS: Record<string, TranslationKey> = { positive: 'research.model.impactName.positive', negative: 'research.model.impactName.negative', neutral: 'research.model.impactName.neutral', none: 'research.model.impactName.none' };
const PROSE_ES: Record<string, string> = {
  'Growth quality is a partial assessment until price/volume/mix, M&A and working-capital drivers are sourced.':
    'La calidad del crecimiento es una evaluación parcial hasta que se contrasten los drivers de precio/volumen/mix, M&A y capital de trabajo.',
  'net income + D&A - maintenance capex - normalized change in working capital':
    'beneficio neto + D&A − capex de mantenimiento − cambio normalizado del capital de trabajo',
};
const DECISION_LABELS: Record<string, TranslationKey> = {
  buy: 'research.journal.decisionName.buy', hold: 'research.journal.decisionName.hold', trim: 'research.journal.decisionName.trim',
  sell: 'research.journal.decisionName.sell', watch: 'research.journal.decisionName.watch', avoid: 'research.journal.decisionName.avoid',
};
const MODEL_STATUS_LABELS: Record<string, TranslationKey> = {
  // Catálogo cerrado de long_term_model_service: ok, insufficient_data,
  // missing_mandatory_drivers, preview_only.
  ok: 'research.model.status.ok',
  blocked: 'research.model.status.blocked',
  insufficient_data: 'research.model.status.insufficient',
  // Estado de snapshots anteriores al 27/10/2026; hoy un KPI sin dato no bloquea.
  missing_mandatory_drivers: 'research.model.status.missingDrivers',
  preview_only: 'research.model.status.preview',
};
function translate(map: Record<string, TranslationKey>, value: string | null | undefined, ti: TiFn, fallback?: string): string {
  if (value == null || value === '') return fallback ?? ti('research.model.na');
  const key = map[value];
  // Estado nuevo del motor: humanizado, nunca el código en crudo.
  return key ? ti(key) : (fallback ?? value.replaceAll('_', ' '));
}

/** Prosa del backend (en inglés): en español se traduce; en inglés se muestra tal cual. */
function backendProse(text: string, locale: Locale): string {
  return locale === 'en' ? text : (PROSE_ES[text] ?? text);
}

/** Fórmula del beneficio del propietario tal como llega del backend. */
export function ownerEarningsFormulaLabel(formula: string, locale: Locale = 'es'): string {
  if (locale === 'en') return formula;
  return PROSE_ES[formula] ?? financialFormula(formula);
}

/** Driver, KPI, entrada o restricción del modelo en español (marco por tipo de empresa primero, luego métricas). */
export function termLabel(raw: string, locale: 'es' | 'en' = 'es'): string {
  return frameworkTerm(raw, locale) ?? metricLabel(raw, locale);
}

function ModelStat({ label, value, positive = false, hint }: { label: string; value: string; positive?: boolean; hint?: string }) {
  return (
    <div className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-4" title={hint}>
      <div className="text-xs font-semibold uppercase text-gray-500">{label}</div>
      <div className={`mt-2 text-2xl font-semibold tabular-nums ${positive ? 'text-teal-300' : 'text-gray-100'}`}>{value}</div>
    </div>
  );
}

const WEIGHTED_SCENARIOS = ['bear', 'base', 'bull'] as const;
function validModelWeight(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
}

export function weightedScenarioValue(scenarios: Record<string, { probability?: unknown; valuation?: { value_per_share?: unknown } | null }>): number | null {
  if (Object.keys(scenarios).length !== WEIGHTED_SCENARIOS.length) return null;
  let weights = 0;
  let weightedValue = 0;
  for (const name of WEIGHTED_SCENARIOS) {
    if (!Object.hasOwn(scenarios, name)) return null;
    const weight = scenarios[name]?.probability;
    const value = scenarios[name]?.valuation?.value_per_share;
    if (!validModelWeight(weight) || typeof value !== 'number' || !Number.isFinite(value)) return null;
    weights += weight;
    weightedValue += weight * value;
  }
  return Math.abs(weights - 1) <= 1e-6 && Number.isFinite(weightedValue) ? weightedValue : null;
}

export function LongTermModelPanel({ model, ticker, t: ti = esT, locale = 'es' }: { model: ResearchLongTermModel | null; ticker?: string; t?: TiFn; locale?: Locale }) {
  const fmt = locale === 'es' ? esFormat : createFormatters(locale);
  const term = (item: string) => termLabel(item, locale);
  const num = (value: number | null | undefined) => compactNumber(value, fmt);
  const pctv = (value: number | null | undefined) => percentage(value, fmt);
  if (!model || !hasModelPanel(model)) {
    return (
      <section className="rounded-lg border border-gray-800 bg-surface-1 p-5">
        <div className="flex items-center gap-2">
          <BrainCircuit aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{ti('research.model.title')}</h2>
        </div>
        <p className="mt-3 text-sm text-gray-500">{model ? ti('research.sectionLoadError', { title: ti('research.fichaSecModelo') }) : ti('research.model.buildFailed')}</p>
      </section>
    );
  }

  const base = model.scenarios.base;
  const year5 = base?.year_5 ?? base?.terminal_year;
  const year5MarginSane = fcfMarginSane(year5?.fcf_margin);
  const terminal = base?.terminal_year;
  const growthAssumption = model.assumptions.revenue_growth;
  const marginAssumption = model.assumptions.fcf_margin;
  // Cabecera honesta: si ningún escenario tiene valor/acción, «completo» y
  // «100 % de los presentes» no bastan; la cabecera nombra la causa.
  const unvaluedCauseKeys = modelUnvaluedCauseKeys(model.scenarios);
  // Auditoría 5 (11-dic-2026): un modelo publicable cuyas 3 valoraciones son
  // nulas pintaba 3× N/D; el bloque de escenarios se oculta y la causa queda
  // en la cabecera («valor/acción no calculable: …»).
  const hasScenarioValuation = Object.values(model.scenarios).some((scenario) => scenario.valuation?.value_per_share != null);
  // Regla única de publicabilidad: un flag rancio a true con estado duro
  // (blocked/insufficient_data) no publica escenarios ni se declara publicable.
  const publishable = modelIsPublishable(model);
  const weightedValuePerShare = weightedScenarioValue(model.scenarios);
  const valuationCurrency = base?.valuation?.currency;
  const weightedMoney = weightedValuePerShare !== null && isModelCurrency(valuationCurrency)
    && Object.values(model.scenarios).every((scenario) => scenario.valuation?.currency === valuationCurrency)
    ? fmt.formatMoney(weightedValuePerShare, valuationCurrency) : null;
  const scenarioMoney = (valuation: typeof base.valuation) => valuation && isModelCurrency(valuation.currency)
    ? fmt.formatMoney(valuation.value_per_share, valuation.currency) : fmt.na;
  // Orden fijo bajista/base/alcista: el orden de claves del JSON persistido
  // no es contrato: sin orden fijo la tabla puede empezar por el alcista.
  const scenarioEntries = [...WEIGHTED_SCENARIOS.filter((name) => Object.hasOwn(model.scenarios, name))
    .map((name) => [name, model.scenarios[name]] as const),
    ...Object.entries(model.scenarios).filter(([name]) => !(WEIGHTED_SCENARIOS as readonly string[]).includes(name))];
  // Pesos enteros que suman 100 exacto (mayor resto): redondear cada peso
  // por su cuenta daba 13+64+24=101 y la tabla no cuadraba consigo misma.
  const scenarioWeight = (name: (typeof WEIGHTED_SCENARIOS)[number]) => {
    const weight: unknown = model.scenarios[name]?.probability;
    return validModelWeight(weight) ? weight : null;
  };
  const shownWeights = displayProbabilitiesPercent({
    bear: scenarioWeight('bear'), base: scenarioWeight('base'), bull: scenarioWeight('bull'),
  });
  const displayModelWeight = (name: string, weight: unknown) => {
    const shown = shownWeights && (WEIGHTED_SCENARIOS as readonly string[]).includes(name)
      ? shownWeights[name as (typeof WEIGHTED_SCENARIOS)[number]] : null;
    if (shown !== null) return fmt.formatPercent(shown / 100, { digits: 0 });
    return validModelWeight(weight) ? pctv(weight) : fmt.na;
  };
  // Coherencia margen: el margen FCF del año terminal base debe leerse
  // contra el normalizado; si difieren, se dice en vez de dejar dos cifras
  // de «margen FCF» sin relación visible en la misma vista.
  const terminalMargin = terminal?.fcf_margin;
  const normalizedMargin = marginAssumption?.value;
  // Reconciliación DCF ↔ reverse: con los mismos inputs son la misma
  // desigualdad; si concluyen opuesto se declara el conflicto y la
  // confianza baja, no se publican dos veredictos sin relación.
  const agreement = publishable && model.reverse_dcf.status === 'ok'
    ? dcfReverseAgreement({
        baseValue: base?.valuation?.value_per_share,
        price: model.reverse_dcf.market_price ?? model.current_price,
        requiredGrowth: model.reverse_dcf.required_revenue_growth,
        baseGrowth: model.reverse_dcf.base_revenue_growth,
      })
    : null;
  // Solo se declara acuerdo/conflicto con dos señales; una sola (partial)
  // ya la cuenta la frase del reverse, sin inflarla a acuerdo pleno.
  const agreementText = agreement === null || agreement.state === 'unknown' || agreement.state === 'partial' ? null
    : agreement.state === 'conflict' ? ti('research.model.agreementConflict')
    : agreement.state === 'in_line' ? ti('research.model.agreementInLine')
    : ti(agreement.direction === 'cheap' ? 'research.model.agreementCheap' : 'research.model.agreementExpensive');
  const marginGap = fcfMarginSane(terminalMargin) && fcfMarginSane(normalizedMargin)
    && Math.abs(terminalMargin - normalizedMargin) > 0.005
    ? ti('research.model.marginGap', { terminal: fcfMarginDisplay(terminalMargin, fmt), normalized: fcfMarginDisplay(normalizedMargin, fmt) })
    : null;

  return (
    <section className="rounded-lg border border-gray-800 bg-surface-1 p-5">
      <div className="mb-4 flex flex-col gap-2 md:flex-row md:items-center">
        <div className="flex items-center gap-2">
          <BrainCircuit aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{ti('research.model.title')}</h2>
        </div>
        <span className="text-xs uppercase tracking-wide text-gray-500 md:ml-auto">
          {/* La cobertura mide valores PRESENTES con fuente, no completitud:
              siempre con su alcance explícito y, si no es publicable
              (missing_inputs, bloqueos o cobertura <60), con la causa visible. */}
          {ti('research.model.horizon', { years: model.horizon_years, status: translate(MODEL_STATUS_LABELS, model.status, ti, etiquetaValor(model.status, locale)) })}
          {ti('research.model.coverage', { pct: fmt.formatNumber(model.source_coverage.coverage_percent, { maximumFractionDigits: 0 }) })}
          {publishable ? '' : ti('research.model.notPublishableTag')}
          {unvaluedCauseKeys.length ? ti('research.model.noValuationTag', { causes: unvaluedCauseKeys.map((key) => ti(key)).join(' · ') }) : ''}
        </span>
      </div>
      <p className="mb-4 text-xs leading-5 text-gray-500">
        {ti('research.model.noteIntro', { version: model.model_version, asOf: model.as_of_period ? ti('research.model.dataAsOf', { period: model.as_of_period }) : ti('research.model.dateNa') })}
        {/* Una sola fuente de verdad (WorldStocks punto 3): la valoración de
            referencia de la ficha es la vista Valoración (motor persistido y
            publicable). Este cálculo interno puede no coincidir con ella. */}
        {ticker ? (
          <>
            {' ('}
            <Link className="relative whitespace-nowrap text-teal-300 underline decoration-gray-700 underline-offset-4 before:absolute before:-inset-x-2 before:-inset-y-4 before:content-[''] hover:text-teal-200" href={`/research/${encodeURIComponent(ticker)}?view=valuation`}>
              {ti('research.model.noteLink')}
            </Link>
            )
          </>
        ) : null}
        {ti('research.model.noteOutro')}
      </p>

      {model.missing_inputs.length ? (
        <div className="mb-4 rounded-md border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300">
          {ti(publishable ? 'research.model.pendingInputs' : 'research.model.notPublishable', { items: model.missing_inputs.map(term).join(', ') })}
        </div>
      ) : null}

      <div className="mb-4 rounded-md border border-gray-800 bg-surface-2/40 p-3 text-xs leading-5 text-gray-400">
        <span className="font-semibold text-gray-300">{ti('research.model.drivers')}</span> {model.framework.revenue_drivers.map(term).join(' · ')}
        <span aria-hidden="true" className="mx-2 text-gray-700">|</span>
        <span className="font-semibold text-gray-300">{ti('research.model.kpis')}</span> {model.framework.kpis.map(term).join(' · ')}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <ModelStat label={ti('research.model.revenueYear', { year: year5?.year ?? ti('research.model.year5') })} value={num(year5?.revenue)} />
        <ModelStat label={ti('research.model.fcfYear', { year: year5?.year ?? ti('research.model.year5') })} value={year5MarginSane ? num(year5?.free_cash_flow) : fmt.na} positive hint={year5MarginSane ? undefined : ti('research.model.fcfOutOfRange')} />
        <ModelStat label={ti('research.model.fcfMarginYear', { year: year5?.year ?? ti('research.model.year5') })} value={fcfMarginDisplay(year5?.fcf_margin, fmt)} hint={year5MarginSane ? undefined : ti('research.model.marginOutOfRange')} />
        <ModelStat label={ti('research.model.fcfPerShare')} value={num(year5?.fcf_per_share)} positive hint={year5?.fcf_per_share == null ? ti('research.model.fcfPerShareNa') : undefined} />
      </div>

      <div className="mt-5 grid grid-cols-1 gap-6 lg:grid-cols-[1.2fr_0.8fr]">
        {/* F319: min-w-0 en las pistas del grid: sin él, el min-content de
            la tabla de escenarios (min-w-[540px]) expandía la pista por
            encima del contenedor a 768-1279px en vez de dejar que el
            wrapper overflow-x-auto recortara con scroll interno. */}
        {/* F27: un modelo no publicable (falta WACC u otro input) NO puede
            ensenar escenarios con valor/accion: serian dos valoraciones
            incompatibles a la vez. Se muestran solo cuando publishable. */}
        {/* Auditoría 5: si las 3 valoraciones son nulas, el bloque salía 3×
            N/D; se oculta entero (la causa sigue en la cabecera). */}
        {publishable && hasScenarioValuation ? (
        <div className="min-w-0">
          <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500">{ti('research.model.scenariosHeading')}</div>
          {/* Móvil: cards sin scroll horizontal */}
          <div className="space-y-3 md:hidden">
            {scenarioEntries.map(([name, scenario]) => {
              const point = scenario.terminal_year;
              return (
                <div key={name} className="rounded-lg border border-gray-800 bg-surface-2/40 p-3">
                  <div className="font-semibold capitalize text-gray-200">{translate(SCENARIO_LABELS, name, ti, etiquetaValor(name, locale))}</div>
                  <dl className="mt-2 space-y-1.5 text-sm">
                    <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('research.model.revenue')}</dt><dd className="tabular-nums text-gray-300">{num(point?.revenue)}</dd></div>
                    <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('research.model.fcf')}</dt><dd className="tabular-nums text-gray-300">{fcfMarginSane(point?.fcf_margin) ? num(point?.free_cash_flow) : fmt.na}</dd></div>
                    <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('research.model.fcfMargin')}</dt><dd className="tabular-nums text-gray-300">{fcfMarginDisplay(point?.fcf_margin, fmt)}</dd></div>
                    <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('research.model.valuePerShare')}</dt><dd className="font-semibold tabular-nums text-teal-200">{scenarioMoney(scenario.valuation)}</dd></div>
                    <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('research.model.scenarioProbability')}</dt><dd className="tabular-nums text-gray-300">{displayModelWeight(name, scenario.probability)}</dd></div>
                    {scenario.valuation == null && scenarioValuationCause(scenario, ti) ? (
                      <p className="[overflow-wrap:anywhere] text-xs leading-5 text-gray-500">{scenarioValuationCause(scenario, ti)}</p>
                    ) : null}
                  </dl>
                </div>
              );
            })}
          </div>
          <div aria-label={ti('research.model.scenariosLabel')} className="hidden overflow-x-auto md:block" role="region" tabIndex={0}>
            <table className="w-full min-w-[540px] text-left text-sm tabular-nums">
              <caption className="sr-only">{ti('research.model.scenariosCaption')}</caption>
              <thead className="text-xs uppercase text-gray-500">
                <tr>
                  <th className="border-b border-gray-800 py-2" scope="col">{ti('research.model.scenario')}</th>
                  <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('research.model.revenue')}</th>
                  <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('research.model.fcf')}</th>
                  <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('research.model.fcfMargin')}</th>
                  <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('research.model.valuePerShare')}</th>
                  <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('research.model.scenarioProbability')}</th>
                </tr>
              </thead>
              <tbody>
                {scenarioEntries.map(([name, scenario]) => {
                  const point = scenario.terminal_year;
                  return (
                    <tr key={name} className="border-b border-gray-900 transition-colors hover:bg-surface-2/40 last:border-0">
                      <th className="py-3 text-left text-sm font-semibold capitalize text-gray-200" scope="row">{translate(SCENARIO_LABELS, name, ti, etiquetaValor(name, locale))}</th>
                      <td className="py-3 text-right text-gray-300">{num(point?.revenue)}</td>
                      <td className="py-3 text-right text-gray-300">{fcfMarginSane(point?.fcf_margin) ? num(point?.free_cash_flow) : fmt.na}</td>
                      <td className="py-3 text-right text-gray-300">{fcfMarginDisplay(point?.fcf_margin, fmt)}</td>
                      <td className="py-3 text-right text-teal-200">
                        {scenarioMoney(scenario.valuation)}
                        {scenario.valuation == null && scenarioValuationCause(scenario, ti) ? (
                          <div className="[overflow-wrap:anywhere] mt-1 text-xs leading-4 text-gray-500">{scenarioValuationCause(scenario, ti)}</div>
                        ) : null}
                      </td>
                      <td className="py-3 text-right text-gray-300">{displayModelWeight(name, scenario.probability)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-sm text-gray-300">
            {weightedMoney !== null
              ? ti('research.model.weightedValue', { value: weightedMoney })
              : ti('research.model.weightedValueIncomplete')}
          </p>
          <ScenarioAssumptions ti={ti} />
        </div>
        ) : null}

        <div className="space-y-3">
          <div className="rounded-md border border-gray-800 p-3">
            <div className="text-xs font-semibold uppercase text-gray-500">{ti('research.model.baseAssumptions')}</div>
            <div className="mt-2 grid gap-2 text-sm">
              <div className="flex justify-between gap-3"><span className="text-gray-400">{ti('research.model.revenueCagr')}</span><span className="tabular-nums text-gray-200">{pctv(growthAssumption?.value)}</span></div>
              <div className="flex justify-between gap-3"><span className="text-gray-400">{ti('research.model.normalizedFcfMargin')}</span><span className="tabular-nums text-gray-200">{fcfMarginDisplay(marginAssumption?.value, fmt)}</span></div>
              {marginGap ? <p className="text-xs leading-5 text-gray-500">{marginGap}</p> : null}
              <div className="flex justify-between gap-3"><span className="text-gray-400"><GlossaryTerm k="roic" icon={false}>ROIC</GlossaryTerm> / <GlossaryTerm k="wacc" icon={false}>WACC</GlossaryTerm> <span className="text-gray-500">{ti('research.model.roicProjected')}</span></span><span className="tabular-nums text-gray-200">{pctv(terminal?.roic)} / {waccDisplay(model.assumptions.wacc, fmt)}</span></div>
              {waccHasSource(model.assumptions.wacc) ? <p className="text-xs leading-5 text-gray-500">{ti('research.model.waccBridge')}</p> : null}
            </div>
            <p className="mt-3 text-xs leading-5 text-gray-500">
              {ti('research.model.revenueSources')} <AssumptionSources fuentes={growthAssumption?.fuentes} ti={ti} /> · {ti('research.model.fcfSources')} <AssumptionSources fuentes={marginAssumption?.fuentes} ti={ti} />
            </p>
          </div>
          <div className="rounded-md border border-gray-800 p-3 text-sm">
            <div className="text-xs font-semibold uppercase text-gray-500">
              <GlossaryTerm k="reverse_dcf" icon={false}>
                Reverse DCF
              </GlossaryTerm>
            </div>
            <p className="mt-2 text-gray-300">
              {model.reverse_dcf.status === 'ok'
                ? ti('research.model.reverseOk', { required: pctv(model.reverse_dcf.required_revenue_growth), base: pctv(model.reverse_dcf.base_revenue_growth), margin: model.reverse_dcf.fcf_margin != null ? ti('research.model.reverseMargin', { margin: pctv(model.reverse_dcf.fcf_margin) }) : '' })
                : ti('research.ficha.reverseDcfUnavailable', { inputs: (model.reverse_dcf.missing_inputs ?? []).map(term).join(', ') || ti('research.ficha.reverseDcfMissingInputs') })}
            </p>
            {agreementText ? <p className={`mt-2 text-xs leading-5 ${agreement?.state === 'conflict' ? 'text-gray-200' : 'text-gray-400'}`} data-testid="dcf-reverse-agreement">{agreementText}</p> : null}
            <p className="mt-2 text-xs leading-5 text-gray-500">
              {ti('research.model.reverseHelp')}
            </p>
            <ImpliedGrowthDetail reverse={model.reverse_dcf} t={ti} locale={locale} />
          </div>
        </div>
      </div>

      <div className="mt-5 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-md border border-gray-800 p-3 text-sm">
          <div className="text-xs font-semibold uppercase text-gray-500">{ti('research.model.growthQuality')}</div>
          <div className="mt-2 text-xl font-semibold capitalize text-gray-200">{translate(QUALITY_LABELS, model.quality_of_growth.quality, ti, etiquetaValor(model.quality_of_growth.quality, locale))}</div>
          <p className="mt-2 text-gray-400">{ti('research.model.growthLine', { cagr: pctv(model.quality_of_growth.revenue_cagr.value), change: pctv(model.quality_of_growth.fcf_margin_change.value) })}</p>
          <p className="mt-2 text-xs leading-5 text-gray-500">{model.quality_of_growth.conclusion ? backendProse(model.quality_of_growth.conclusion, locale) : model.quality_of_growth.conclusion}</p>
        </div>
        <div className="rounded-md border border-gray-800 p-3 text-sm">
          <div className="text-xs font-semibold uppercase text-gray-500">{ti('research.model.ownerEarnings')}</div>
          <div className="mt-2 text-xl font-semibold tabular-nums text-gray-200">{num(model.owner_earnings.value)}</div>
          <p className="mt-2 text-xs leading-5 text-gray-500">{model.owner_earnings.status === 'ok' ? ownerEarningsFormulaLabel(model.owner_earnings.formula, locale) : ti('research.model.insufficient', { items: (model.owner_earnings.missing_inputs ?? []).map(term).join(', ') })}</p>
        </div>
        <div className="rounded-md border border-gray-800 p-3 text-sm">
          <div className="text-xs font-semibold uppercase text-gray-500">{ti('research.model.opportunity')}</div>
          <div className="mt-2 text-sm font-semibold text-gray-200">{locale === 'en' ? model.framework.label : frameworkLabel(model.framework.label)}</div>
          {hasMarketSummary(model.market_opportunity) ? (
            <>
              <p className="mt-2 text-gray-400">{ti('research.model.tamLine', { tam: num(model.market_opportunity.top_down.tam.value), bottom: num(model.market_opportunity.bottom_up.value) })} <span className="text-xs uppercase text-gray-500">{ti('research.model.tamInferred')}</span></p>
              <p className="mt-2 text-gray-400">{ti('research.model.binding', { constraint: model.market_opportunity.constraints.binding_constraint ? termLabel(model.market_opportunity.constraints.binding_constraint, locale) : ti('research.model.unknownConstraint') })}</p>
              <p className="mt-2 text-xs leading-5 text-gray-500">
                {translate(VERDICT_LABELS, model.market_opportunity.verdict.label, ti, etiquetaValor(model.market_opportunity.verdict.label, locale))} ·{' '}
                {model.market_opportunity.verdict.conclusion.startsWith('Base revenue uses') && model.market_opportunity.verdict.base_revenue_to_binding_capacity != null
                  ? ti('research.model.verdictBaseUses', { pct: fmt.formatPercent(model.market_opportunity.verdict.base_revenue_to_binding_capacity) })
                  : model.market_opportunity.verdict.conclusion}
              </p>
            </>
          ) : (
            <p className="mt-2 text-gray-400">{ti('research.sectionLoadError', { title: ti('research.fichaSecOportunidad') })}</p>
          )}
        </div>
      </div>

      <div className="mt-5 grid gap-6 lg:grid-cols-2">
        <div>
          <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500">{ti('research.model.mustBeTrue')}</div>
          <ul className="space-y-2 text-sm">
            {model.what_must_be_true.map((item) => (
              <li key={item.id} className="flex gap-2 text-gray-300">
                <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-gray-400" />
                <span><span className="block text-xs text-gray-400">{modelConditionState(item, waccHasSource(model.assumptions.wacc), ti)}</span>{conditionInSpanish(item, model.market_opportunity?.constraints?.binding_constraint, waccHasSource(model.assumptions.wacc), ti, fmt, locale)}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500">{ti('research.model.timeline')}</div>
          <div className="space-y-2 text-sm">
            {model.timeline.slice(0, 4).map((event, index) => (
              <div key={`${event.date}-${event.title}-${index}`} className="rounded-md border border-gray-800 p-2">
                <div className="flex justify-between gap-3"><span className="font-medium text-gray-300">{event.title}</span><span className="text-xs text-gray-500">{event.date ? fmt.formatMarketDate(event.date.slice(0, 10)) : ti('research.model.na')}</span></div>
                <div className="mt-1 text-xs text-gray-500">{etiquetaTipoEvento(event.type, locale)} · {sourceDisplay(event.source, ti)} · {ti('research.model.impact', { impact: translate(IMPACT_LABELS, event.thesis_impact, ti, etiquetaValor(event.thesis_impact, locale)) })}</div>
              </div>
            ))}
            {!model.timeline.length ? <div className="text-sm text-gray-500">{ti('research.model.noEvents')}</div> : null}
          </div>
        </div>
      </div>

      <p className="mt-5 border-t border-gray-800 pt-3 text-xs leading-5 text-gray-500">
        {ti(model.historical_review.years_covered === 1 ? 'research.model.historyOne' : 'research.model.historyOther', { years: model.historical_review.years_covered, first: model.historical_review.first_year ?? ti('research.model.na'), last: model.historical_review.last_year ?? ti('research.model.na'), horizon: model.horizon_years })}
      </p>
    </section>
  );
}

function expectationRows(reviews: ResearchExpectationReview[], ti: TiFn = esT, fmt: Formatters = esFormat): ExpectationRow[] {
  const year = new Date().getUTCFullYear();
  return reviews.map((review) => {
    const comparable = review.expected_value != null && review.actual_value != null && Number.isFinite(review.expected_value) && Number.isFinite(review.actual_value);
    return {
      id: review.id,
      year: review.fiscal_year,
      metric: expectationMetricLabel(review.metric, ti),
      expected: compactNumber(review.expected_value, fmt),
      actual: compactNumber(review.actual_value, fmt),
      status: comparable ? reviewStatusLabel(review.status, ti) : ti('research.expect.noComparison'),
      pending: !comparable && review.actual_value == null && review.fiscal_year >= year,
    };
  });
}

/**
 * «Contra tesis v3 · modelo v2». El servicio guarda el número de versión en
 * `metadata` al registrar la decisión; los `*_version_id` son claves internas
 * y no se muestran.
 */
export function journalVersionLabel(entry: Pick<ResearchDecisionJournalEntry, 'thesis_version_id' | 'model_version_id' | 'metadata'>, ti: TiFn = esT): string {
  const number = (value: unknown) => (typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : null);
  const thesisVersion = number(entry.metadata?.thesis_version);
  const modelVersion = number(entry.metadata?.model_version);
  const thesis = thesisVersion !== null
    ? ti('research.journal.thesisVersion', { version: thesisVersion })
    : entry.thesis_version_id !== null ? ti('research.journal.thesisRecorded') : ti('research.journal.thesisNone');
  const model = modelVersion !== null
    ? ti('research.journal.modelVersion', { version: modelVersion })
    : entry.model_version_id !== null ? ti('research.journal.modelRecorded') : ti('research.journal.modelNone');
  return ti('research.journal.versionAgainst', { thesis, model });
}

export function DecisionAndRealityPanel({
  ticker,
  decisions,
  reviews,
  trades = [],
  alerts = [],
  t: ti = esT,
  locale = 'es',
}: {
  ticker: string;
  decisions: ResearchDecisionJournalEntry[];
  reviews: ResearchExpectationReview[];
  /** Compras/ventas del ticker (IBKR o manuales) que se pueden enlazar. */
  trades?: JournalTrade[];
  alerts?: ResearchAlert[];
  /** Traductor y locale del idioma elegido (por defecto español). */
  t?: TiFn;
  locale?: Locale;
}) {
  const fmt = locale === 'es' ? esFormat : createFormatters(locale);
  const trade = (item: JournalTrade) => describeTrade(item, ti, locale);
  const availableFilings = alerts.flatMap((alert) => {
    const source = alert.metadata?.source as { document_id?: unknown; published_at?: unknown } | undefined;
    const url = safeHttpUrl(alert.source_url);
    const documentId = source?.document_id;
    const rule = alert.metadata?.thesis_rule as { status?: unknown; metric?: unknown; operator?: unknown; threshold?: unknown } | undefined;
    if (alert.alert_type !== 'thesis_invalidation_filing' || !url
        || typeof documentId !== 'number' || !Number.isSafeInteger(documentId) || documentId < 1
        || documentId !== alert.metadata?.document_id
        || typeof alert.metadata?.thesis_version_id !== 'number' || rule?.status !== 'crossed'
        || typeof rule.metric !== 'string' || typeof rule.operator !== 'string'
        || typeof rule.threshold !== 'number') return [];
    const date = typeof source?.published_at === 'string' ? fmt.formatDate(source.published_at) : null;
    const criterion = `${metricLabel(rule.metric, locale)} ${rule.operator} ${fmt.formatNumber(rule.threshold, { maximumFractionDigits: 8 })}`;
    const reference = ti('research.journal.filingDocumentReference', { id: documentId });
    const filename = new URL(url).pathname.split('/').filter(Boolean).at(-1);
    return [{ id: alert.id, url, label: [reference, criterion, filename, date].filter(Boolean).join(' · ') }];
  });
  const selectClass = 'h-11 rounded-md border border-gray-700/80 bg-surface-2 px-3 text-base text-gray-200 sm:h-10 sm:text-sm';
  return (
    <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <div className="surface-card scroll-mt-24 rounded-lg border border-gray-700/60 bg-surface-1 p-5" id="diario-decisiones">
        <div className="mb-4 flex items-center gap-2">
          <GitBranch aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{ti('research.journal.title')}</h2>
        </div>
        <details open={decisions.length > 0} className="rounded-lg border border-gray-800 px-3 py-1">
          <summary className="min-h-11 cursor-pointer py-3 text-sm font-medium text-teal-300">{ti('research.journal.submit')}</summary>
          <div className="pb-3 pt-1">
            <MutationForm
              aria-label={ti('research.journal.formAria')}
              action={createResearchDecision.bind(null, ticker)}
              className="grid grid-cols-1 gap-3"
              preserveInputsOnError
              resetOnSuccess
              successMessage={ti('research.journal.recorded')}
            >
              <select aria-label={ti('research.journal.decision')} className={selectClass} defaultValue="hold" name="decision">
                {Object.entries(DECISION_LABELS).map(([value, key]) => <option key={value} value={value}>{ti(key)}</option>)}
              </select>
              <Textarea aria-label={ti('research.journal.rationale')} className="border-gray-700 bg-transparent text-gray-100" name="rationale" placeholder={ti('research.journal.rationalePh')} required />
              <Textarea aria-label={ti('research.journal.mustBeTrue')} className="border-gray-700 bg-transparent text-gray-100" name="what_must_be_true" placeholder={ti('research.journal.mustBeTruePh')} />
              <Textarea aria-label={ti('research.journal.risks')} className="border-gray-700 bg-transparent text-gray-100" name="risks" placeholder={ti('research.journal.risksPh')} />
              <Textarea aria-label={ti('research.journal.invalidations')} className="border-gray-700 bg-transparent text-gray-100" name="invalidation_conditions" placeholder={ti('research.journal.invalidationsPh')} />
              {trades.length > 0 ? (
                <select aria-label={ti('research.journal.trade')} className={selectClass} defaultValue="" name="transaction_id">
                  <option value="">{ti('research.journal.noTrade')}</option>
                  {trades.map((item) => (
                    <option key={item.id} value={item.id}>{trade(item)}</option>
                  ))}
                </select>
              ) : null}
              {availableFilings.length > 0 ? (
                <JournalFilingSelect options={availableFilings} selectClass={selectClass}
                  label={ti('research.journal.filingAlert')}
                  noneLabel={ti('research.journal.noFilingAlert')}
                  sourceLabel={ti('research.changesFeed.openExactSource')} />
              ) : null}
              <Button type="submit">{ti('research.journal.submit')}</Button>
            </MutationForm>
          </div>
        </details>
        <div className="mt-5 space-y-3">
          {decisions.length === 0 ? (
            <p className="text-sm text-gray-500">{ti('research.journal.empty')}</p>
          ) : <>{decisions.slice(0, 8).map((entry) => (
            <div className="rounded-md border border-gray-800 p-3" key={entry.id}>
              <div className="flex items-center justify-between gap-3">
                <Badge variant="outline">{DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision}</Badge>
                <span className="text-xs text-gray-500">{entry.decision_date}</span>
              </div>
              <p className="mt-2 text-sm text-gray-300">{entry.rationale}</p>
              {(() => {
                // Memoria de la decisión: las condiciones que el usuario escribió
                // al decidir («qué debe cumplirse») se guardaban y alimentaban al
                // Cerebro, pero nunca se le devolvían en pantalla.
                const conditions = (entry.what_must_be_true ?? []).filter((item) => typeof item === 'string' && item.trim());
                return conditions.length ? (
                  <div className="mt-2 rounded border border-gray-800 bg-surface-2/40 p-2">
                    <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">{ti('research.journal.mustBeTrue')}</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-gray-300">
                      {conditions.map((condition, index) => <li key={`${condition}-${index}`}>{condition}</li>)}
                    </ul>
                  </div>
                ) : null;
              })()}
              <p className="mt-2 text-xs text-gray-500">
                {journalVersionLabel(entry, ti)}
                {entry.status === 'reviewed' ? ` · ${ti('research.journal.statusReviewed')}` : entry.status === 'open' ? ` · ${ti('research.journal.statusOpen')}` : entry.status ? ` · ${etiquetaValor(entry.status, locale)}` : ''}
                {entry.price != null && Number.isFinite(entry.price) ? ` · ${ti('research.journal.priceAtDecision', { price: fmt.formatNumber(entry.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) })}` : ''}
              </p>
              {(() => {
                const evidence = entry.metadata?.filing_evidence as { source_url?: unknown; thesis_version?: unknown } | undefined;
                const href = typeof evidence?.source_url === 'string' ? safeHttpUrl(evidence.source_url) : null;
                if (!href || typeof evidence?.thesis_version !== 'number') return null;
                return <p className="mt-2 text-xs text-gray-400">
                  {ti('research.journal.filingAgainstThesis', { version: evidence.thesis_version })}{' '}
                  <a className="inline-flex min-h-11 items-center text-teal-300 underline" href={href} target="_blank" rel="noreferrer">
                    {ti('research.changesFeed.openExactSource')}
                  </a>
                </p>;
              })()}
              {entry.risks?.length ? (
                <p className="mt-1 text-xs leading-5 text-gray-400"><span className="text-gray-300">{ti('research.journal.risksLabel')}</span> {entry.risks.join(' · ')}</p>
              ) : null}
              {entry.invalidation_conditions?.length ? (
                <p className="mt-1 text-xs leading-5 text-gray-400"><span className="text-gray-300">{ti('research.journal.invalidationsLabel')}</span> {entry.invalidation_conditions.join(' · ')}</p>
              ) : null}
              {entry.outcome ? (
                <p className="mt-1 text-xs leading-5 text-teal-200">
                  <span>{ti('research.journal.outcomeLabel')}</span>{' '}
                  {ti(({
                    confirmed: 'research.journal.outcomeConfirmed',
                    refuted: 'research.journal.outcomeRefuted',
                    mixed: 'research.journal.outcomeMixed',
                    inconclusive: 'research.journal.outcomeInconclusive',
                  } as const)[entry.outcome.verdict])}
                  {' — '}{entry.outcome.note}
                  {entry.outcome.return_since_decision_pct !== null && entry.outcome.return_since_decision_pct !== undefined
                    ? ` (${fmt.formatPercent(entry.outcome.return_since_decision_pct, { fromRatio: false, digits: 1, signDisplay: 'always' })})` : ''}
                </p>
              ) : (
                <details className="mt-2">
                  <summary className="inline-flex min-h-11 cursor-pointer items-center text-xs text-teal-300 sm:min-h-0">{ti('research.journal.outcomeSubmit')}</summary>
                  <MutationForm aria-label={ti('research.journal.outcomeFormAria', { date: entry.decision_date })} action={recordResearchDecisionOutcome.bind(null, ticker, entry.id)} className="mt-2 grid grid-cols-1 gap-2" resetOnSuccess successMessage={ti('research.journal.outcomeRecorded')}>
                    <select aria-label={ti('research.journal.outcomeVerdict')} className={selectClass} defaultValue="mixed" name="verdict">
                      <option value="confirmed">{ti('research.journal.outcomeConfirmed')}</option>
                      <option value="refuted">{ti('research.journal.outcomeRefuted')}</option>
                      <option value="mixed">{ti('research.journal.outcomeMixed')}</option>
                      <option value="inconclusive">{ti('research.journal.outcomeInconclusive')}</option>
                    </select>
                    <Textarea aria-label={ti('research.journal.outcomeNote')} className="border-gray-700 bg-transparent text-gray-100" name="note" placeholder={ti('research.journal.outcomeNotePh')} required />
                    <Button size="sm" type="submit" variant="outline">{ti('research.journal.outcomeSubmit')}</Button>
                  </MutationForm>
                </details>
              )}
              {entry.transaction ? (
                <div className="mt-2 rounded border border-teal-900/50 bg-teal-950/10 p-2 text-xs leading-5 text-gray-300">
                  <p><span className="text-teal-300">{ti('research.journal.tradeLabel')}</span> {trade(entry.transaction)}</p>
                  {isAutoLinked(entry.metadata) ? (
                    <div className="text-gray-300" data-testid="journal-auto-link-badge">
                      <Badge variant="outline">{ti('research.journal.autoLinked')}</Badge>{' '}
                      {ti('research.journal.autoLinkedHelp')}
                    </div>
                  ) : <p className="text-teal-300" data-testid="journal-confirmed-link">{ti('research.journal.confirmed')}</p>}
                  <p className="text-gray-400" title={ti('research.journal.marginHint')}>{describeFairValue(entry.fair_value_on_day, ti, locale)}</p>
                  <MutationForm aria-label={ti('research.journal.unlinkFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })} action={linkResearchDecisionTrade.bind(null, ticker, entry.id)} className="mt-1" successMessage={ti('research.journal.unlinked')}>
                    <input name="transaction_id" type="hidden" value="" />
                    <button className="inline-flex min-h-11 items-center text-gray-500 underline hover:text-gray-300 sm:min-h-0" type="submit">{isAutoLinked(entry.metadata) ? ti('research.journal.fixUnlink') : ti('research.journal.unlink')}</button>
                  </MutationForm>
                </div>
              ) : trades.length > 0 ? (
                <MutationForm aria-label={ti('research.journal.linkFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })} action={linkResearchDecisionTrade.bind(null, ticker, entry.id)} className="mt-2 flex flex-wrap items-center gap-2" successMessage={ti('research.journal.linked')}>
                  {ambiguousCandidateIds(entry.metadata) && tradesForEntry(trades, entry.metadata).length === 0 ? (
                    <p className="w-full text-xs leading-5 text-gray-300" data-testid="journal-unavailable-link" role="status">
                      {ti('research.journal.unavailable')}
                    </p>
                  ) : isSuggested(entry.metadata) ? (
                    <p className="w-full text-xs leading-5 text-gray-300" data-testid="journal-suggested-link" role="status">
                      {ti('research.journal.suggested')}
                    </p>
                  ) : ambiguousCandidateIds(entry.metadata) ? (
                    <p className="w-full text-xs leading-5 text-gray-300" data-testid="journal-ambiguous-link" role="status">
                      {ti('research.journal.ambiguous')}
                    </p>
                  ) : null}
                  {tradesForEntry(trades, entry.metadata).length > 0 ? (
                    <>
                  <select aria-label={ti('research.journal.linkLabel')} className={`${selectClass} min-h-11 text-base sm:h-9 sm:min-h-0 sm:text-sm`} defaultValue="" name="transaction_id" required>
                    <option disabled value="">{ti('research.journal.linkPlaceholder')}</option>
                    {tradesForEntry(trades, entry.metadata).map((item) => (
                      <option key={item.id} value={item.id}>{trade(item)}</option>
                    ))}
                  </select>
                  <Button size="sm" type="submit" variant="outline">{isSuggested(entry.metadata) ? ti('research.journal.confirmLink') : ti('research.journal.link')}</Button>
                    </>
                  ) : null}
                </MutationForm>
              ) : null}
              {!entry.transaction && (entry.metadata?.auto_link as { status?: unknown } | undefined)?.status === 'user_unlinked' ? (
                <p className="mt-2 text-xs text-gray-400" data-testid="journal-no-operation">{ti('research.journal.userNoTrade')}</p>
              ) : null}
              {!entry.transaction && ambiguousCandidateIds(entry.metadata) ? (
                <MutationForm aria-label={ti('research.journal.noTradeFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })} action={linkResearchDecisionTrade.bind(null, ticker, entry.id)} className="mt-1" successMessage={ti('research.journal.markedNoTrade')}>
                  <input name="transaction_id" type="hidden" value="" />
                  <button className="inline-flex min-h-11 items-center text-gray-500 underline hover:text-gray-300 sm:min-h-0" type="submit">{ti('research.journal.noLink')}</button>
                </MutationForm>
              ) : null}
            </div>
          ))}
          {decisions.length > 8 ? <p className="text-xs text-gray-500">{ti('research.auditDetail.moreItems', { count: decisions.length - 8 })}</p> : null}
          </>}
        </div>
      </div>

      <div className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-5">
        <div className="mb-4 flex items-center gap-2">
          <BarChart3 aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{ti('research.expect.title')}</h2>
          <MutationForm aria-label={ti('research.expect.formAria')} action={reviewResearchExpectations.bind(null, ticker)} className="ml-auto" successMessage={ti('research.expect.compared')}>
            <Button size="sm" type="submit" variant="outline">{ti('research.expect.compareNow')}</Button>
          </MutationForm>
        </div>
        {reviews.length === 0 ? (
          <p className="text-sm text-gray-500">{ti('research.expect.empty')}</p>
        ) : (
          <ExpectationsList rows={expectationRows(reviews, ti, fmt)} />
        )}
      </div>
    </section>
  );
}

function AssumptionSources({ fuentes, ti = esT }: { fuentes?: Array<{ fact_id: number; titulo: string | null; url: string | null; fecha: string | null }>; ti?: TiFn }) {
  if (!fuentes || fuentes.length === 0) return <>{ti('research.modelSources.none')}</>;
  return (
    <>
      {fuentes.map((fuente, index) => (
        <span key={fuente.fact_id}>
          {index > 0 ? ', ' : ''}
          {fuente.url && /^https:\/\//.test(fuente.url) ? (
            <a href={safeHttpUrl(fuente.url) ?? undefined} target="_blank" rel="noopener noreferrer" className="text-teal-400 underline">
              {fuente.titulo ?? ti('research.modelSources.official')}
            </a>
          ) : (
            (fuente.titulo ?? ti('research.modelSources.official'))
          )}
          {fuente.fecha ? ` (${fuente.fecha})` : ''}
        </span>
      ))}
    </>
  );
}


/** Candidatas detectadas, sin confirmación del usuario. */
function ambiguousCandidateIds(metadata: Record<string, unknown> | undefined): number[] | null {
  const link = metadata?.auto_link as { status?: unknown; candidate_transaction_ids?: unknown } | undefined;
  const sug = metadata?.auto_link as { status?: unknown; candidate_transaction_id?: unknown } | undefined;
  if (sug?.status === 'suggested' && typeof sug.candidate_transaction_id === 'number') return [sug.candidate_transaction_id];
  if (!link || link.status !== 'ambiguous' || !Array.isArray(link.candidate_transaction_ids)) return null;
  const ids = link.candidate_transaction_ids.filter((id): id is number => typeof id === 'number');
  return ids;
}

/** Con ambigüedad, el selector ofrece SOLO las candidatas que siguen existiendo (puede quedar vacío); nunca todas. */
function tradesForEntry(trades: JournalTrade[], metadata: Record<string, unknown> | undefined): JournalTrade[] {
  const ids = ambiguousCandidateIds(metadata);
  if (!ids) return trades;
  const subset = trades.filter((trade) => ids.includes(trade.id));
  return subset;
}

function isAutoLinked(metadata: Record<string, unknown> | undefined): boolean {
  const link = metadata?.auto_link as { status?: unknown } | undefined;
  return link?.status === 'linked';
}

function isSuggested(metadata: Record<string, unknown> | undefined): boolean {
  return (metadata?.auto_link as { status?: unknown } | undefined)?.status === 'suggested';
}

function ImpliedGrowthDetail({ reverse, t: ti, locale = 'es' }: { reverse: Parameters<typeof impliedGrowthView>[0]; t: TranslateFn; locale?: Locale }) {
  const view = impliedGrowthView(reverse, locale);
  if (!view.perpetual && !view.split.length && !view.grid) return null;
  return (
    <div className="mt-3 space-y-3 border-t border-gray-800 pt-3" data-testid="implied-growth">
      <div className="text-xs font-semibold uppercase text-gray-500">{ti('research.ficha.impliedGrowthTitle')}</div>
      {view.perpetual ? <p className="text-gray-300">{ti('research.ficha.impliedGrowthPerpetual', { value: view.perpetual })}</p> : null}
      {view.split.length ? (
        <div>
          <p className="text-xs text-gray-500">{ti('research.ficha.impliedGrowthSplitTitle')}</p>
          <ul className="mt-1 space-y-1">
            {view.split.map((part) => (
              <li key={part.label} className="flex items-center gap-2 text-xs">
                <span className="w-32 shrink-0 text-gray-400">{part.label}</span>
                <span className="h-2 flex-1 rounded bg-gray-800"><span className="block h-2 rounded bg-teal-400/60" style={{ width: `${part.width}%` }} /></span>
                <span className="w-10 text-right tabular-nums text-gray-200">{part.share}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {view.grid ? (
        // WCAG 2.1.1: el contenedor con scroll horizontal debe ser region
        // enfocable (con teclado no hay barra de scroll), como el de arriba.
        <div aria-label={ti('research.ficha.impliedGrowthGridLabel')} className="overflow-x-auto" role="region" tabIndex={0}>
          <p className="text-xs text-gray-500">{ti('research.ficha.impliedGrowthGridLabel')}</p>
          <table className="mt-1 w-full text-xs tabular-nums">
            <thead><tr><th className="text-left font-normal text-gray-500" scope="col"><span className="sr-only">WACC</span></th>{view.grid.columns.map((column) => <th key={column} scope="col" className="px-1 text-right font-normal text-gray-500">{column}</th>)}</tr></thead>
            <tbody>
              {view.grid.rows.map((row) => (
                <tr key={row.label}>
                  <th scope="row" className="text-left font-normal text-gray-400">{row.label}</th>
                  {row.cells.map((cell, index) => <td key={index} className={`px-1 text-right ${cell.base ? 'font-semibold text-teal-300' : 'text-gray-300'}`}>{cell.text}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
