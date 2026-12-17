import { Badge } from '@/components/ui/badge';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { naFor } from '@/lib/format';
import { metricLabel } from '@/lib/research/metric-labels';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { hasUnverifiedResearchMoneyUnit } from '@/lib/research/monetary-unit';
import {
  type ResearchTtm,
  ttmHasData,
  ttmPanelMetrics,
  ttmPeriodText,
  ttmProvenanceLabel,
  ttmQuartersText,
} from '@/lib/research/ttm-display';
import { ttmFormulaText, ttmNoteText } from '@/lib/research/ttm-note-text';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import type { GlossaryKey } from '@/lib/glossary';

// Métricas con jerga que el glosario explica en lenguaje llano (tooltip).
const METRIC_GLOSSARY: Record<string, GlossaryKey> = {
  free_cash_flow: 'flujo_caja_libre',
  net_debt: 'deuda_neta',
  eps: 'bpa',
  eps_diluted: 'bpa',
  market_cap: 'capitalizacion',
  roic: 'roic',
};

/**
 * Fundamentales actuales en TTM (últimos 4 trimestres) con respaldo FY.
 * La procedencia se dice una vez sobre la rejilla (informes oficiales) y
 * solo la excepción lleva marca: la cifra estimada (Q4 = FY − 9 meses, o
 * un trimestre sacado de acumulados). Repetir la insignia en cada tarjeta
 * era ruido; sin marca = oficial, con marca = estimado.
 */
export function TtmPanel({ ttm, locale = DEFAULT_LOCALE }: { ttm: ResearchTtm | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!ttmHasData(ttm)) {
    // A stored CapEx that is not safe to show is not proof that no quarter exists.
    const hasStoredCapex = ttm?.metrics.some((metric) => metric.metric === 'capital_expenditure' && metric.value !== null);
    return (
      <p className="text-sm text-gray-400">{t(hasStoredCapex ? 'research.ttm.noData' : 'research.ttm.empty')}</p>
    );
  }
  const metrics = ttmPanelMetrics(ttm);
  return (
    <div>
      <p className="mb-3 text-sm text-gray-400">{t('research.ttm.provenanceLine')}</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {metrics.map((metric) => {
          const quarters = ttmQuartersText(metric.quarters, locale);
          const unitUnverified = metric.value !== null && String(metric.value).trim() !== ''
            && Number.isFinite(Number(metric.value)) && hasUnverifiedResearchMoneyUnit(metric.unit);
          return (
            <div className="rounded-lg border border-gray-800 p-4" key={metric.metric}>
              <div className="flex items-center justify-between gap-3">
                <span className="min-w-0 break-words font-medium text-gray-200">{METRIC_GLOSSARY[metric.metric]
                  ? <GlossaryTerm k={METRIC_GLOSSARY[metric.metric]}>{metricLabel(metric.metric, locale)}</GlossaryTerm>
                  : metricLabel(metric.metric, locale)}</span>
                {metric.provenance === 'INFERIDO' ? (
                  <Badge className="shrink-0" variant="outline">{ttmProvenanceLabel(metric.provenance, locale)}</Badge>
                ) : null}
              </div>
              <div className="mt-2 text-xl text-teal-300">
                {metric.value === null ? naFor(locale) : formatResearchMetric(metric.value, metric.unit ?? '', locale)}
              </div>
              {unitUnverified ? <p className="mt-1 text-xs font-medium text-amber-200">{t('research.monetaryUnitUnverified')}</p> : null}
              <div className="mt-2 text-xs text-gray-500">{ttmPeriodText(metric, locale)}</div>
              {quarters ? <div className="mt-1 text-xs leading-5 text-gray-500">{t('research.ttm.sumOf', { quarters })}</div> : null}
              {metric.note ? <div className="mt-1 text-xs leading-5 text-gray-400/80">{ttmNoteText(metric.note, locale)}</div> : null}
            </div>
          );
        })}
      </div>
      <p className="mt-3 text-xs leading-5 text-gray-500">{ttmFormulaText(ttm?.formula, locale)}</p>
    </div>
  );
}
