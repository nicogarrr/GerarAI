import { Check, Minus, X } from 'lucide-react';

import type { MoatScoreMetric } from '@/lib/actions/research.actions';
import { moatLabel } from '@/lib/glossary';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createFormatters, type Formatters } from '@/lib/format';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { InfoTip } from '@/components/ui/info-tip';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { safeHttpUrl } from '@/lib/safe-http-url';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
/** Fallback español sin RequestScope (tests y render directo): el acceso es de main (lib/i18n/t). */
const esT: TiFn = t;
const esFormat = createFormatters('es');

type MoatCheck = {
  check: string;
  metric: string;
  threshold: string | null;
  value: string | null;
  passed: boolean | null;
  reason?: string;
  source_fact_ids?: number[];
};

const CHECK_LABELS: Record<string, TranslationKey> = {
  fcf_margin_5y_gt_5pct: 'research.moat.check.fcfMargin',
  net_margin_5y_gt_15pct: 'research.moat.check.netMargin',
  roe_5y_gt_15pct: 'research.moat.check.roe',
  roa_5y_gt_7pct: 'research.moat.check.roa',
  roic_gt_wacc: 'research.moat.check.roic',
  cfroi_approx_gt_wacc: 'research.moat.check.cfroi',
  owner_earnings_5y_positive: 'research.moat.check.ownerEarnings',
  capex_to_da_5y_le_150pct: 'research.moat.check.capexDa',
};

const PERCENT_METRICS = new Set([
  'fcf_margin_5y',
  'net_margin_5y',
  'roe_5y',
  'roa_5y',
  'roic',
  'cfroi_approx',
  'wacc',
]);

function formatCheckValue(check: MoatCheck, ti: TiFn, { formatCompact, formatNumber, formatPercent }: Formatters): string {
  if (check.value === null) return ti('research.moat.noData');
  if (PERCENT_METRICS.has(check.metric)) return formatPercent(check.value);
  if (check.metric === 'owner_earnings_5y') return formatCompact(check.value);
  return formatNumber(check.value, { maximumFractionDigits: 2 });
}

function formatThreshold(check: MoatCheck, { formatNumber, formatPercent }: Formatters): string {
  if (check.check === 'roic_gt_wacc' || check.check === 'cfroi_approx_gt_wacc') {
    return check.threshold === null ? '> WACC' : `> WACC (${formatPercent(check.threshold)})`;
  }
  if (check.check === 'owner_earnings_5y_positive') return '> 0';
  if (check.check === 'capex_to_da_5y_le_150pct') {
    return `≤ ${formatNumber(check.threshold ?? '1.5', { maximumFractionDigits: 1 })}`;
  }
  return check.threshold === null ? '' : `> ${formatPercent(check.threshold)}`;
}

function CheckIcon({ passed, ti }: { passed: boolean | null; ti: TiFn }) {
  if (passed === null) return <Minus aria-label={ti('research.moat.iconNa')} className="h-4 w-4 shrink-0 text-gray-500" />;
  if (passed) return <Check aria-label={ti('research.moat.iconPass')} className="h-4 w-4 shrink-0 text-teal-300" />;
  return <X aria-label={ti('research.moat.iconFail')} className="h-4 w-4 shrink-0 text-rose-400" />;
}

/**
 * Panel del marco de calidad (MOAT V2): score + 8 checks trazables con
 * valor y umbral. Los checks sin datos quedan como no evaluables; nunca
 * cuentan como superados.
 */
export function MoatPanel({ metric, company, ti = esT, fmt = esFormat }: { metric: MoatScoreMetric; company: { company_type: string; sector: string; factor_tags: string[]; valuation_model: string }; ti?: TiFn; fmt?: Formatters }) {
  const trace = metric.calculation_trace as {
    checks?: MoatCheck[];
    checks_evaluable?: number;
    checks_total?: number;
    score?: number;
    profile?: string;
    profile_label?: string;
    profile_reason?: string;
    score_comparable?: boolean;
  };
  // Old persisted V2 rows may predate profile-aware backend recalculation.
  // Fail closed on the company's explicit metadata even before the next refresh.
  const kind = company.company_type.toLowerCase();
  const tags = company.factor_tags.map((tag) => tag.toLowerCase());
  const model = company.valuation_model.toLowerCase();
  const earlyStage = kind.includes('pre_fcf') || kind.includes('pre_revenue') || tags.includes('pre_fcf');
  const financial = ['bank', 'insurer', 'insurance', 'asset_manager'].some((term) => kind.includes(term)) ||
    company.sector.toLowerCase() === 'financials';
  const cyclical = tags.includes('cyclical') || tags.includes('commodities') ||
    ['mining', 'commodity'].some((term) => kind.includes(term));
  const growth = tags.includes('growth') || kind.includes('growth') ||
    tags.includes('speculative') || model.includes('speculative');
  const unknown = ['', 'research_candidate', 'unknown', 'unassigned'].includes(kind) ||
    ['', 'unassigned', 'unknown'].includes(model);
  const historicalScoreNotComparable = earlyStage || financial || cyclical || growth || unknown;
  const profileLabel = ti(earlyStage ? 'research.moat.profile.early' :
    financial ? 'research.moat.profile.financial' : cyclical ? 'research.moat.profile.cyclical' :
    growth ? 'research.moat.profile.growth' : 'research.moat.profile.unclassified');
  const telecomEarlyStage = earlyStage && (
    tags.includes('telecom') || kind.includes('telecom')
  );
  const evidenceToReview = ti(telecomEarlyStage ?
    'research.moat.evidence.telecom' :
    earlyStage ? 'research.moat.evidence.early' :
    financial ? 'research.moat.evidence.financial' :
    cyclical ? 'research.moat.evidence.cyclical' :
    growth ? 'research.moat.evidence.growth' :
    'research.moat.evidence.other');
  const traceMatchesCurrentProfile = trace.profile === (
    earlyStage ? 'early_stage' : financial ? 'financial' : cyclical ? 'cyclical' :
    growth ? 'growth' : unknown ? 'unknown' : 'mature'
  );
  const rawChecks = Array.isArray(trace.checks) ? trace.checks : [];
  const isDecimal = (value: unknown) => typeof value === 'string' &&
    /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value) && Number.isFinite(Number(value));
  const hasDiagnosticInput = (check: MoatCheck) =>
    Object.hasOwn(CHECK_LABELS, check.check) && typeof check.passed === 'boolean' &&
    isDecimal(check.value) && isDecimal(check.threshold) &&
    Array.isArray(check.source_fact_ids) && check.source_fact_ids.length > 0 &&
    check.source_fact_ids.every((id) => Number.isSafeInteger(id) && id > 0);
  const diagnostic = unknown && !(earlyStage || financial || cyclical || growth) && trace.profile === 'unknown' &&
    trace.score_comparable === false && (metric.status === 'ok' || metric.status === 'partial') &&
    rawChecks.some(hasDiagnosticInput);
  // Un check que el frontend no conoce no se pinta como «sin datos» con su
  // valor crudo al lado: fuera de la lista y fuera de los conteos, para
  // que score/evaluables/total hablen de las mismas filas que se ven.
  const knownChecks = rawChecks.filter((check) => Object.hasOwn(CHECK_LABELS, check.check));
  const hasUnknownChecks = knownChecks.length !== rawChecks.length;
  const checks = diagnostic ? knownChecks.map((check) =>
    hasDiagnosticInput(check) ? check : { ...check, passed: null, value: null, threshold: null },
  ) : knownChecks;
  const evaluable = diagnostic || hasUnknownChecks ? checks.filter((check) => check.passed !== null).length
    : (trace.checks_evaluable ?? checks.filter((check) => check.passed !== null).length);
  const total = diagnostic ? Object.keys(CHECK_LABELS).length
    : hasUnknownChecks ? checks.length
    : (trace.checks_total ?? checks.length);
  const score = hasUnknownChecks
    ? checks.filter((check) => check.passed === true).length
    : (trace.score ?? checks.filter((check) => check.passed === true).length);
  if ((trace.score_comparable === false || historicalScoreNotComparable) && !diagnostic) {
    return <div className="space-y-3 text-sm leading-6 text-gray-300">
      <p className="font-semibold text-gray-100">{ti('research.moat.notComparable.title')}</p>
      <p>{ti('research.moat.notComparable.profile', { profile: historicalScoreNotComparable ? profileLabel : ti('research.moat.profile.general') })}
        {' '}{traceMatchesCurrentProfile ? trace.profile_reason : ti('research.moat.notComparable.basis')}</p>
      {!traceMatchesCurrentProfile && trace.profile ? <p className="font-medium text-gray-200">{ti('research.moat.notComparable.stale')}</p> : null}
      <p>{ti('research.moat.notComparable.why')}</p>
      <p><span className="font-medium text-gray-100">{ti('research.moat.notComparable.lookAt')}</span>{evidenceToReview} {ti('research.moat.notComparable.noSources')}</p>
      <p className="text-xs text-gray-500">{ti('research.moat.notComparable.footer')}</p>
    </div>;
  }

  if (metric.status === 'unavailable' || checks.length === 0) {
    return (
      <p className="text-sm leading-6 text-gray-400">
        {ti('research.moat.unavailable')}
      </p>
    );
  }

  return (
    <div>
      {diagnostic ? <p className="mb-3 text-sm leading-6 text-gray-300" role="status">
        {ti('research.moat.unknownProfileEvaluable', { evaluable, total })}
      </p> : <div className="mb-4 flex flex-wrap items-baseline gap-2">
        <span className="text-2xl font-semibold text-gray-100">
          {score}/{evaluable}
        </span>
        <span className="text-sm text-gray-400">
          {ti('research.moat.passed')}
          {evaluable < total ? ti('research.moat.missing', { count: total - evaluable }) : ''}
        </span>
        {metric.status === 'partial' ? (
          <span className="rounded-full border border-gray-700 bg-surface-2 px-2 py-0.5 text-sm text-gray-300">
            {ti('research.moat.partial')}
          </span>
        ) : null}
      </div>}
      <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {checks.map((check) => (
          <li
            className="flex min-w-0 items-center gap-3 rounded-lg border border-gray-800 bg-black/30 px-3 py-2.5"
            key={check.check}
          >
            <CheckIcon passed={check.passed} ti={ti} />
            <span className="min-w-0 flex-1 break-words text-sm text-gray-200">
              {CHECK_LABELS[check.check] ? ti(CHECK_LABELS[check.check]) : ti('research.moat.noData')}
            </span>
            <span className="shrink-0 text-right text-xs text-gray-400">
              <span className="block font-medium text-gray-300">{formatCheckValue(check, ti, fmt)}</span>
              <span className="block">{formatThreshold(check, fmt)}</span>
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs leading-5 text-gray-500">
        {/* profile_label del backend viene en español: en inglés se usa la
            etiqueta i18n del perfil, no el texto crudo mezclado. */}
        {ti('research.moat.footer', { profile: diagnostic ? ti('research.moat.profile.unclassified') : fmt.locale === 'en' || !trace.profile_label ? ti(trace.profile === 'early_stage' ? 'research.moat.profile.early' : trace.profile === 'financial' ? 'research.moat.profile.financial' : trace.profile === 'cyclical' ? 'research.moat.profile.cyclical' : trace.profile === 'growth' ? 'research.moat.profile.growth' : trace.profile === 'unknown' ? 'research.moat.profile.unclassified' : 'research.moat.generalProfile') : trace.profile_label, version: /v(\d+)$/i.exec(metric.definition_version)?.[1] ? `V${/v(\d+)$/i.exec(metric.definition_version)?.[1]}` : 'V2' })}
      </p>
    </div>
  );
}


/** Clasificación conceptual independiente de los umbrales financieros. */
export function MoatClassificationPanel({ moat, ti = esT, locale = DEFAULT_LOCALE }: { moat: import('@/lib/actions/research.actions').ResearchMoat | null; ti?: TiFn; locale?: Locale }) {
  if (!moat?.nico_mapping) return null;
  return <section className="space-y-3" aria-label={ti('research.moat.types.label')}>
    <h2 className="text-lg font-semibold text-gray-100">{ti('research.moat.types.title')}</h2>
    <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
      {Object.entries(moat.nico_mapping.types).map(([key, title]) => <li key={key} className="min-w-0 rounded-lg border border-gray-800 p-3">
        <h3 className="text-sm text-gray-200">{title}</h3>
        <p className="mt-1 text-xs text-gray-400">{(() => { const count = moat.moats.filter(item => item.nico_classification?.type === key).length; return count === 1 ? ti('research.moat.types.countOne', { count }) : ti('research.moat.types.countOther', { count }); })()}</p>
      </li>)}
    </ul>
    <details className="text-xs text-gray-400"><summary className="min-h-11 cursor-pointer py-2 sm:min-h-10">{ti('research.moat.types.mapping')}</summary>
      <ul className="mt-2 space-y-1">{Object.entries(moat.nico_mapping.mapping).map(([source, target]) => <li key={source}>{moatLabel(source, ti)}: {moat.nico_mapping?.types[target]}</li>)}{moat.nico_mapping.unclassified.map(source => <li key={source}>{moatLabel(source, ti)}: {ti('research.moat.types.unclassified')}</li>)}</ul>
      <p className="mt-2">{ti('research.moat.types.note')}</p>
    </details>
  </section>;
}

/**
 * Método junto al resultado: versión del scoring, agregado (nunca un 0
 * disfrazado) y categorías no puntuadas con el motivo literal del backend.
 * Payloads antiguos sin estos campos no renderizan nada: omitir, no inventar.
 */
export function MoatMethodPanel({ moat, ti = esT, locale = DEFAULT_LOCALE }: { moat: import('@/lib/actions/research.actions').ResearchMoat | null; ti?: TiFn; locale?: Locale }) {
  if (!moat?.score_version || !moat.aggregate) return null;
  const { aggregate } = moat;
  // Motivo de no puntuada: etiqueta conocida o genérico, nunca el token
  // crudo del backend (status/status_label) en pantalla.
  const reasonByType = new Map((moat.unevaluated_moats ?? []).map((item) => [item.type,
    item.status === 'insufficient_evidence' || item.status === 'no_evidence'
      ? ti('research.moat.method.reasonNoEvidence')
      : ti('research.moat.method.notEvaluableShort')]));
  // Sin categorías evaluadas no se escribe «0 de N» como si fuera un
  // resultado (auditoría 6, hallazgo 16): es ausencia de dato y se dice así.
  const evaluatedCount = moat.categories_evaluated ?? aggregate.evaluated_categories.length;
  const totalCount = moat.categories_total ?? (aggregate.evaluated_categories.length + aggregate.excluded_categories.length);
  // Cobertura de evidencia junto al agregado: con menos del 90 % de
  // categorías puntuadas el número es parcial y se rotula como tal, para
  // que un 80/100 sobre 2 de 10 categorías no se lea como un 80 sólido.
  const coverage = totalCount > 0 ? evaluatedCount / totalCount : null;
  const partialCoverage = aggregate.strength !== null && coverage !== null && coverage < 0.9;
  const coveragePercent = coverage === null ? null
    : new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'percent', maximumFractionDigits: 0 }).format(coverage);
  return <section className="space-y-3" aria-label={ti('research.moat.method.label')}>
    <h2 className="flex items-center gap-1 text-lg font-semibold text-gray-100">{ti('research.moat.method.title')}<InfoTip label={ti('research.moat.method.title')}><p>{ti('research.moat.method.notEvaluable')}</p></InfoTip></h2>
    <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
      <p className="text-sm text-gray-200">
        <span className="font-semibold text-gray-100">{ti('research.moat.method.aggregate')}: </span>
        {aggregate.strength === null
          ? <span className="font-medium text-gray-300">{ti('research.moat.method.notEvaluableShort')}</span>
          : <span className="text-gray-100">{ti('research.moat.method.strength', { value: aggregate.strength })}</span>}
      </p>
      <p className="mt-1 text-sm leading-6 text-gray-400">
        {evaluatedCount > 0 ? <>
          {ti('research.moat.method.evaluatedCount', { evaluated: evaluatedCount, total: totalCount })}
          {coveragePercent ? <>{' · '}{ti('research.moat.method.coverage', { percent: coveragePercent })}</> : null}
          {partialCoverage ? <>{' · '}<span className="font-medium text-gray-300">{ti('research.moat.method.partialCoverage')}</span></> : null}
        </> : null}
      </p>
      {moat.inferred_context?.revenue ? <div className="mt-3 border-t border-gray-800 pt-3">
        <p className="text-sm font-medium text-gray-200">{ti('research.moat.method.inferredTitle')} <span className="text-xs uppercase text-gray-500">{ti('research.moat.method.inferredTag')}</span></p>
        <p className="mt-1 text-xs leading-5 text-gray-500">{ti('research.moat.method.inferredNote')}</p>
        <ul className="mt-2 space-y-1 text-sm text-gray-300">
          <li>{ti('research.moat.method.revenue', { year: moat.inferred_context.revenue.fiscal_year })}: {formatResearchMetric(moat.inferred_context.revenue.value, moat.inferred_context.revenue.unit, locale)}</li>
          {moat.inferred_context.operating_margin !== null ? <li>{ti('research.moat.method.operatingMargin')}: {new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'percent', maximumFractionDigits: 1 }).format(moat.inferred_context.operating_margin)}</li> : null}
          {moat.inferred_context.roe !== null ? <li>{ti('research.moat.method.roe')}: {new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'percent', maximumFractionDigits: 1 }).format(moat.inferred_context.roe)}</li> : null}
          <li className="text-gray-400">{ti('research.moat.method.tamLowerBound')}</li>
        </ul>
      </div> : null}
      {aggregate.excluded_categories.length ? <details className="mt-2">
        <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300">{ti('research.moat.method.unevaluatedTitle')}</summary>
        <ul className="mt-1 space-y-1 text-sm leading-6 text-gray-400">
          {aggregate.excluded_categories.map((item) => <li key={item.type}>
            <span className="text-gray-300">{moatLabel(item.type, ti)}</span>{': '}{reasonByType.get(item.type) ?? ti('research.moat.method.notEvaluableShort')}
          </li>)}
        </ul>
      </details> : null}
      <p className="mt-3 text-sm text-gray-500">
        {ti('research.moat.method.version', { version: /_V(\d+)$/.exec(moat.score_version)?.[1] ?? '—' })}
        {' · '}<a className="text-teal-300 underline" href="/metodologia#moat-evidencia">{ti('research.moat.method.link')}</a>
      </p>
    </div>
  </section>;
}

export function MoatChecklistPanel({ moat, ti = esT }: { moat: import('@/lib/actions/research.actions').ResearchMoat | null; ti?: TiFn }) {
  if (!moat?.qualitative_checklist) return null;
  return <section className="space-y-3" aria-label={ti('research.moat.checklist.label')}>
    <h2 className="text-lg font-semibold text-gray-100">{ti('research.moat.checklist.title')}</h2>
    {moat.qualitative_checklist.map(item => <div className="min-w-0 rounded-lg border border-gray-800 p-3" key={item.id}>
      <h3 className="text-sm font-medium text-gray-200">{item.question}</h3>
      {!item.excerpts.length ? <p className="mt-2 text-xs text-gray-500">{ti('research.moat.checklist.noEvidence')}</p> : <details>
        <summary className="inline-flex min-h-11 cursor-pointer items-center text-xs text-gray-400">{ti('research.moat.checklist.relatedCount', { count: item.excerpts.length })}</summary>
        {item.excerpts.map((excerpt, index) => <blockquote className="mt-3 border-l border-gray-700 pl-3 text-sm text-gray-300" key={index}>
          <p className="break-words">{excerpt.quote}</p>
          <a className="mt-1 block break-words text-xs text-teal-300 underline" href={safeHttpUrl(excerpt.source_url) ?? undefined} target="_blank" rel="noopener noreferrer">{excerpt.source_title}</a>
          <span className="text-xs text-gray-500">{ti(excerpt.relation === 'contradicts' ? 'research.moat.checklist.against' : excerpt.relation === 'supports' ? 'research.moat.checklist.for' : 'research.moat.checklist.unclassified')}</span>
        </blockquote>)}
      </details>}
    </div>)}
  </section>;
}
