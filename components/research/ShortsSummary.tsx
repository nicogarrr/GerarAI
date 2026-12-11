import Link from 'next/link';

import { getPublicShorts } from '@/lib/actions/public-shorts.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import { shortsText } from '@/lib/research/shorts-text';

/**
 * Resumen de posiciones cortas dentro de Seguimiento. Reutiliza la misma
 * lectura y las mismas etiquetas que /research/[ticker]/shorts; si la fuente
 * no responde, muestra el estado honesto y el enlace a la vista completa.
 */
export default async function ShortsSummary({ ticker }: { ticker: string }) {
  const [t, fmt] = await Promise.all([getT(), getFormat()]);
  const result = await getPublicShorts(ticker).catch(() => null);
  const data = result?.data;
  const na = fmt.na;
  return (
    <div className="space-y-3">
      {!result ? (
        <p className="text-sm text-gray-400">{t('research.publicShorts.readError')}</p>
      ) : (
        <>
          <p className="text-sm text-gray-400">
            {t('research.publicShorts.lastLookup', {
              date: result.fetched_at ? fmt.formatUserDateTime(result.fetched_at) : na,
            })}
          </p>
          {result.reason ? <p role="status" className="text-sm text-amber-300">{shortsText(result.reason, fmt.locale)}</p> : null}
          {data ? (
            data.source === 'CNMV' ? (
              <p className="text-lg text-gray-100">
                {t('research.publicShorts.publicTotal', {
                  percent: data.public_total_percent == null
                    ? na
                    : fmt.formatPercent(data.public_total_percent, { fromRatio: false, digits: 2 }),
                })}
              </p>
            ) : (
              <dl className="grid gap-3 sm:grid-cols-2">
                <div>
                  <dt className="text-xs uppercase tracking-wide text-gray-500">{t('research.publicShorts.shortRatio')}</dt>
                  <dd className="text-gray-100">{data.short_volume_ratio == null ? na : fmt.formatPercent(data.short_volume_ratio, { digits: 2 })}</dd>
                </div>
                <div>
                  <dt className="text-xs uppercase tracking-wide text-gray-500">{t('research.publicShorts.shortVolume')}</dt>
                  <dd className="text-gray-100">{data.short_volume == null ? na : fmt.formatNumber(data.short_volume, { maximumFractionDigits: 0 })}</dd>
                </div>
              </dl>
            )
          ) : (
            <p className="text-sm text-gray-400">{t('research.publicShorts.noData')}</p>
          )}
        </>
      )}
      <Link className="inline-flex min-h-11 items-center text-sm text-teal-300 underline underline-offset-2 hover:text-teal-200" href={`/research/${encodeURIComponent(ticker)}/shorts`}>
        {t(result && !data ? 'research.publicShorts.openToRefresh' : 'research.publicShorts.title', { ticker })}
      </Link>
    </div>
  );
}
