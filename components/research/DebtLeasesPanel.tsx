import { Badge } from '@/components/ui/badge';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { factSourceUrl } from '@/components/research/FactSource';
import {
  debtLeasesCloseDate,
  debtLeasesHasData,
  debtLeasesHeadline,
  debtLeasesPartLabelKey,
  debtLeasesParts,
  debtLeasesPeriodKind,
  debtLeasesReasonKey,
  type DebtLeasesResponse,
} from '@/lib/research/debt-leases';

/**
 * Deuda neta canónica de la ficha (GET /api/companies/{ticker}/debt-leases).
 * Una sola cifra principal —la misma que imprime la tesis— con su fecha de
 * cierre, el desglose por partida con enlace al documento fuente y la nota
 * del servicio. Sin datos no se inventa cifra ni se cae al TTM: se enseña
 * el motivo que devuelve el backend.
 */
export function DebtLeasesPanel({ data, locale = DEFAULT_LOCALE }: { data: DebtLeasesResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!debtLeasesHasData(data)) {
    const reasonKey = data ? debtLeasesReasonKey(data.reason) : null;
    const close = debtLeasesCloseDate(data, locale);
    const kind = debtLeasesPeriodKind(data);
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.debtLeases.noData')}</p>
        {reasonKey ? <p className="mt-1 text-xs leading-5 text-gray-400">{t(reasonKey)}</p> : null}
        {close ? <p className="mt-1 text-xs text-gray-400">{t('research.debtLeases.closeDate', { date: kind ? `${close} · ${kind}` : close })}</p> : null}
      </div>
    );
  }
  const headline = debtLeasesHeadline(data);
  if (!headline) {
    return <p className="text-sm text-gray-400">{t('research.debtLeases.noData')}</p>;
  }
  const unit = data.unit;
  const close = debtLeasesCloseDate(data, locale);
  const kind = debtLeasesPeriodKind(data);
  const parts = debtLeasesParts(data);
  return (
    <div>
      <div className="flex items-center justify-between gap-3">
        <span className="min-w-0 break-words font-medium text-gray-200">{t('research.debtLeases.headlineEx')}</span>
        <Badge className="shrink-0" variant="outline">{t('research.ttm.provOfficial')}</Badge>
      </div>
      <div className="mt-2 text-xl text-teal-300">
        {formatResearchMetric(headline.value, unit, locale)}
      </div>
      {close ? <div className="mt-2 text-xs text-gray-400">{t('research.debtLeases.closeDate', { date: kind ? `${close} · ${kind}` : close })}</div> : null}
      {headline.withLeases !== null ? (
        <div className="mt-2 text-sm text-gray-300">
          {t('research.debtLeases.headlineWith')}: <span className="whitespace-nowrap tabular-nums">{formatResearchMetric(headline.withLeases, unit, locale)}</span>
        </div>
      ) : null}
      {parts.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {parts.map(({ key, part }) => {
            const sourceUrl = factSourceUrl(part.source_url);
            const href = sourceUrl?.startsWith('https://') ? sourceUrl : null;
            const reported = formatGeneratedDate(part.reported_on, undefined, locale);
            return (
              <li key={key} className="rounded-lg border border-gray-800 p-3">
                <div className="flex items-center justify-between gap-3">
                  <span className="min-w-0 break-words text-sm text-gray-200">{t(debtLeasesPartLabelKey(key))}</span>
                  <span className="shrink-0 text-sm tabular-nums text-gray-100">
                    {formatResearchMetric(part.value, unit, locale)}
                  </span>
                </div>
                <div className="mt-1 text-xs text-gray-400 [overflow-wrap:anywhere]">
                  {href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200">
                      {part.source?.trim() || t('research.facts.sourceTitle')}
                    </a>
                  ) : part.source?.trim() ? (
                    <span>{part.source.trim()}</span>
                  ) : null}
                  {reported ? (
                    <span>{href || part.source?.trim() ? ' · ' : ''}{t('research.facts.publishedDate', { date: reported })}</span>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
      {data.operating_leases_may_be_partial ? (
        <p className="mt-3 text-xs leading-5 text-amber-300/80">{t('research.debtLeases.leasesPartialNote')}</p>
      ) : null}
      {data.short_term_investments_included === false ? (
        <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.debtLeases.noShortTermInvestments')}</p>
      ) : null}
      <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.debtLeases.formula')}</p>
    </div>
  );
}
