import { EmptyState } from '@/components/ui/empty-state';
import { PagedList } from '@/components/ui/pagination';
import { FactSource, factSourceUrl } from '@/components/research/FactSource';
import { FactCalculatedLabel } from '@/components/research/FactCalculatedLabel';
import { factBalanceNotice, factCrossAudit, factDisplayAudit, factStalenessNotice } from '@/lib/research/fact-display-audit';
import { financialPeriod } from '@/lib/research/financial-display';
import { metricLabel } from '@/lib/research/metric-labels';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import type { GlossaryKey } from '@/lib/glossary';
import { formatResearchMetric } from '@/lib/research/metric-value';
import type { ResearchFact } from '@/lib/actions/research.actions';
import type { ReactNode } from 'react';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { naFor } from '@/lib/format';

function metricValue(value: number | string | null | undefined, unit: string, locale: Locale) {
  const unknown = createTranslator(locale)('research.facts.unknown');
  if (value === null || value === undefined) return unknown;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? formatResearchMetric(parsed, unit, locale) : unknown;
}

/** Métricas cuya etiqueta lleva jerga (CFROI/WACC/ROIC…): en la ficha se
 *  pintan como término de glosario táctil (en Simple, objetivo de 48 px con
 *  la (i) visible), nunca como sigla sin explicación. El resto de etiquetas
 *  ya son lenguaje llano y no llevan tooltip. */
const METRIC_GLOSSARY: Record<string, GlossaryKey> = {
  cfroi: 'cfroi',
  cfroi_approx: 'cfroi',
  wacc: 'wacc',
  traceable_wacc: 'wacc',
  roic: 'roic',
  ROIC: 'roic',
  roic_adjusted: 'roic',
  incremental_roic: 'roic',
  owner_earnings: 'owner_earnings',
  margen_seguridad: 'margen_seguridad',
  free_cash_flow: 'flujo_caja_libre',
  net_debt: 'deuda_neta',
  market_cap: 'capitalizacion',
  eps: 'bpa',
  eps_diluted: 'bpa',
};

function MetricLabel({ metric, locale }: { metric: string; locale: Locale }) {
  const label = metricLabel(metric, locale);
  const key = METRIC_GLOSSARY[metric];
  return key ? <GlossaryTerm k={key}>{label}</GlossaryTerm> : <>{label}</>;
}

/** Hechos visibles en móvil antes de paginar */
const FACTS_MOBILE_PAGE = 10;

/** La cifra enlaza a su fuente cuando el backend trae URL real del documento. */
function FactValueLink({ fact, children, locale }: { fact: ResearchFact; children: ReactNode; locale: Locale }) {
  const href = factSourceUrl(fact.source_url);
  if (!href) return <>{children}</>;
  return (
    <a
      className="inline-flex min-h-11 min-w-11 items-center underline-offset-2 transition hover:text-teal-200 hover:underline"
      href={href}
      rel="noopener noreferrer"
      target="_blank"
      title={fact.source_title ?? createTranslator(locale)('research.facts.sourceTitle')}
    >
      {children}
    </a>
  );
}

export function FactCard({ fact, ticker, staleness, locale = 'es', audit: auditProp }: { fact: ResearchFact; ticker: string; staleness: string | null; locale?: Locale; audit?: string | null }) {
  const audit = auditProp !== undefined ? auditProp : factDisplayAudit(ticker, fact, locale);
  return (
    <div className="min-w-0 rounded-lg border border-gray-800 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 break-words font-medium text-gray-200"><MetricLabel metric={fact.metric} locale={locale} /></span>
        <span className={`text-sm font-semibold ${audit ? 'text-gray-400' : 'text-teal-300'}`}>{audit ? naFor(locale) : <><FactValueLink fact={fact} locale={locale}>{metricValue(fact.value, fact.unit, locale)}</FactValueLink><FactCalculatedLabel fact={fact} locale={locale} /></>}</span>
      </div>
      {audit ? <p className="mt-2 text-xs text-gray-400">{audit}</p> : null}
      {!audit && staleness ? <p className="mt-2 text-xs text-gray-400">{staleness}</p> : null}
      <div className="mt-1.5 flex flex-wrap gap-2 text-xs text-gray-500">
        <span>{financialPeriod(fact.period, locale)}</span>
      </div>
      <FactSource fact={fact} locale={locale} />
    </div>
  );
}

export function FactTable({ facts, ticker, locale = 'es' }: { facts: ResearchFact[]; ticker: string; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!facts.length) {
    return (
      <EmptyState
        description={t('research.facts.emptyDescription')}
        title={t('research.facts.emptyTitle')}
      />
    );
  }
  // El último hecho de cada métrica (la lista viene ordenada por año fiscal
  // descendente) es el que un lector toma por «estado actual».
  const latestFiscalYear = facts.reduce((acc, fact) => Math.max(acc, fact.fiscal_year ?? 0), 0) || null;
  const latestIdByMetric = new Map<string, number>();
  for (const fact of facts) {
    if (!latestIdByMetric.has(fact.metric)) latestIdByMetric.set(fact.metric, fact.id);
  }
  const stalenessOf = (fact: ResearchFact) =>
    factStalenessNotice(fact, { isLatestForMetric: latestIdByMetric.get(fact.metric) === fact.id, latestFiscalYear }, locale);
  // Cruces entre hechos del mismo periodo: BPA fósil (acciones implícitas
  // lejos del recuento actual) en cuarentena y balance que no cuadra con aviso.
  const auditOf = (fact: ResearchFact) =>
    factDisplayAudit(ticker, fact, locale) ?? factCrossAudit(fact, facts, locale);
  const noticeOf = (fact: ResearchFact) => factBalanceNotice(fact, facts, locale) ?? stalenessOf(fact);
  const hasUnofficial = facts.some((fact) => String(fact.source_type ?? '').toUpperCase() === 'YAHOO_FUNDAMENTALS');
  return (
    <>
      {hasUnofficial ? (
        <p className="mb-3 text-xs text-gray-400" role="note">
          {t('research.facts.unofficial')}
        </p>
      ) : null}
      {/* Móvil: cards paginadas (Anterior/Siguiente), sin «ver más» ni corte silencioso */}
      <div className="space-y-3 md:hidden">
        <PagedList
          items={facts.map((fact) => ({ key: `fact-${fact.id}`, node: <FactCard audit={auditOf(fact)} fact={fact} locale={locale} staleness={noticeOf(fact)} ticker={ticker} /> }))}
          label={t('research.facts.label')}
          pageSize={FACTS_MOBILE_PAGE}
        />
      </div>
      {/* Escritorio: tabla completa */}
      <div aria-label={t('research.facts.label')} className="hidden overflow-x-auto md:block" role="region" tabIndex={0}>
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{t('research.facts.caption')}</caption>
        <thead className="text-xs uppercase text-gray-500">
          <tr>
            <th className="border-b border-gray-800 py-2" scope="col">{t('research.facts.colMetric')}</th>
            <th className="border-b border-gray-800 py-2" scope="col">{t('research.facts.colPeriod')}</th>
            <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('research.facts.colValue')}</th>
          </tr>
        </thead>
        <tbody>
          {facts.map((fact) => (
            <tr key={fact.id} className="text-gray-300">
              <th className="border-b border-gray-900 py-2 text-left text-sm font-medium" scope="row"><MetricLabel metric={fact.metric} locale={locale} /><FactSource fact={fact} locale={locale} /></th>
              <td className="border-b border-gray-900 py-2">{financialPeriod(fact.period, locale)}</td>
              <td className="border-b border-gray-900 py-2 text-right">{auditOf(fact) ? <span className="text-gray-400">{naFor(locale)}<span className="mt-1 block text-xs text-gray-400">{auditOf(fact)}</span></span> : <><FactValueLink fact={fact} locale={locale}>{metricValue(fact.value, fact.unit, locale)}</FactValueLink><FactCalculatedLabel fact={fact} locale={locale} />{noticeOf(fact) ? <span className="mt-1 block text-xs text-gray-400">{noticeOf(fact)}</span> : null}</>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </>
  );
}
