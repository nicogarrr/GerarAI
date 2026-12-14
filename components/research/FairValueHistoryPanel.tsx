import { createFormatters, isValidCurrencyCode } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { boundedSafetyMargin, plausibleSafetyMargin } from '@/lib/research/valuation-summary';
import {
  buildFairValueHistory,
  type FairValueHistoryVersion,
} from '@/lib/research/fair-value-history';

/**
 * Histórico del valor justo entre versiones publicadas de la tesis: la
 * cifra que el usuario vio en cada versión, el precio de entonces, el
 * margen que implicaba y cuánto se movió la valoración al republicar.
 * Reusa las versiones ya cargadas por la ficha (sin petición extra); una
 * versión sin valor esperado publicable es N/D, nunca se rellena.
 */
export function FairValueHistoryPanel({
  versions,
  currency,
  locale = DEFAULT_LOCALE,
}: {
  versions: FairValueHistoryVersion[];
  currency?: string | null;
  locale?: Locale;
}) {
  const t = createTranslator(locale);
  const points = buildFairValueHistory(versions, locale);
  if (points.length === 0) return null;
  const fmt = createFormatters(locale);
  const money = (value: number | null) => value === null
    ? fmt.na
    : currency && isValidCurrencyCode(currency)
      ? fmt.formatPrice(value, currency)
      : fmt.formatNumber(value, { maximumFractionDigits: 2 });
  const pct = (value: number | null) => value === null
    ? fmt.na
    : fmt.formatPercent(value, { digits: 1, signDisplay: 'always' });
  // Margen de entonces: fuera de la banda 0,2x-5x no se lee como señal
  // (N/D); dentro, ≤ -100 % acotado. El cambio entre versiones no se toca.
  const marginPct = (value: number | null) => {
    const plausible = plausibleSafetyMargin(value);
    if (plausible === null) return fmt.na;
    const bounded = boundedSafetyMargin(plausible);
    return `${bounded.capped ? '≤ ' : ''}${pct(bounded.value)}`;
  };
  const valid = points.filter((point) => point.value !== null);
  // Serie cronológica para la línea; con menos de dos cifras no hay línea
  // que dibujar y la tabla ya cuenta lo que hay.
  const chronological = [...valid].reverse();
  const values = chronological.map((point) => point.value as number);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const polyline = chronological.length >= 2
    ? chronological.map((point, index) => {
        const x = (index / (chronological.length - 1)) * 100;
        const y = span === 0 ? 50 : 90 - (((point.value as number) - min) / span) * 80;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(' ')
    : null;
  const first = chronological[0];
  const last = chronological[chronological.length - 1];
  const totalChange = first && last && first !== last && first.value !== null && last.value !== null
    ? last.value / first.value - 1
    : null;

  return (
    <section aria-label={t('research.fairValueHistory.title')} className="mb-4" data-testid="fair-value-history">
      <h3 className="text-sm font-semibold text-gray-100">{t('research.fairValueHistory.title')}</h3>
      {valid.length === 0 ? (
        <p className="mt-2 text-sm text-gray-400">{t('research.fairValueHistory.noData')}</p>
      ) : (
        <>
          {polyline ? (
            <svg
              aria-label={t('research.fairValueHistory.chartLabel')}
              className="mt-3 h-16 w-full text-teal-300"
              preserveAspectRatio="none"
              role="img"
              viewBox="0 0 100 100"
            >
              <polyline fill="none" points={polyline} stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </svg>
          ) : null}
          {totalChange !== null && first && last ? (
            <p className="mt-2 text-sm tabular-nums text-gray-300">
              {t('research.fairValueHistory.summary', {
                pct: pct(totalChange),
                from: first.version,
                to: last.version,
              })}
            </p>
          ) : null}
          <div
            aria-label={t('research.fairValueHistory.title')}
            className="scroll-affordance-x mt-2 overflow-x-auto"
            role="region"
            tabIndex={0}
          >
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
                  <th className="sticky left-0 bg-gray-900 py-2 pr-4" scope="col">{t('research.fairValueHistory.version')}</th>
                  <th className="whitespace-nowrap px-3 py-2" scope="col">{t('research.fairValueHistory.date')}</th>
                  <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.fairValueHistory.value')}</th>
                  <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.fairValueHistory.priceThen')}</th>
                  <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.fairValueHistory.marginThen')}</th>
                  <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.fairValueHistory.change')}</th>
                </tr>
              </thead>
              <tbody>
                {points.map((point) => (
                  <tr className="border-b border-gray-900" key={point.version}>
                    <th className="sticky left-0 bg-gray-900 py-2 pr-4 text-left font-normal tabular-nums text-gray-200" scope="row">
                      v{point.version}
                    </th>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums text-gray-400">{fmt.formatUserDate(point.createdAt)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">
                      {money(point.value)}
                      {point.value !== null && point.basisLabel ? (
                        <span className="text-xs text-gray-500">{point.basisLabel}</span>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{money(point.price)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{marginPct(point.margin)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{pct(point.change)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="mt-3 text-xs leading-5 text-gray-500">{t('research.fairValueHistory.footnote')}</p>
    </section>
  );
}
