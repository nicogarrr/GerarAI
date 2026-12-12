import Link from 'next/link';

import FairValueWarnings from '@/components/research/FairValueWarnings';
import { Badge } from '@/components/ui/badge';
import { createFormatters, isValidCurrencyCode } from '@/lib/format';
import { frameworkTerm } from '@/lib/research/framework-terms';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { metricLabel } from '@/lib/research/metric-labels';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

/**
 * La ÚNICA tarjeta de «Valor justo» de la ficha. Lee la precedencia canónica
 * del backend (tesis publicada > motor publicable > tesis antigua > motor
 * orientativo) y declara procedencia, fecha y estado. El resto de cifras de la
 * ficha (base/bear/bull del modelo, mediana de analistas, margen de la tesis)
 * son escenarios o referencias: no se rotulan como valor justo.
 */
export function FairValueCard({
  reading,
  ticker,
  locale = 'es',
  compact = false,
}: {
  /** null = la lectura falló; no se pinta una tarjeta vacía que parezca «sin dato». */
  reading: CanonicalFairValue | null;
  ticker: string;
  locale?: Locale;
  compact?: boolean;
}) {
  const t = createTranslator(locale);
  if (!reading) return null;

  const { formatMarketDate, formatNumber, formatPrice } = createFormatters(locale);
  const hasValue = typeof reading.value === 'number' && Number.isFinite(reading.value) && reading.value > 0;
  const valueText = hasValue
    ? reading.currency && isValidCurrencyCode(reading.currency)
      ? formatPrice(reading.value, reading.currency)
      : formatNumber(reading.value, { maximumFractionDigits: 2 })
    : null;
  const status = hasValue
    ? !reading.publishable
      ? t('research.fairValueCard.statusIndicative')
      : reading.stale
        ? t('research.fairValueCard.statusStale')
        : t('research.fairValueCard.statusPublishable')
    : t('research.fairValueCard.statusNoValue');
  const sourceLabel = fairValueLabelText(reading.label, locale);
  // El backend devuelve la precedencia en español; en inglés se usa la
  // traducción local para no mezclar idiomas en la misma frase.
  const precedence = locale === 'en'
    ? t('research.fairValueCard.precedenceFallback')
    : reading.precedence ?? t('research.fairValueCard.precedenceFallback');
  const missing = (reading.missing_inputs ?? [])
    .filter(Boolean)
    .map((item) => frameworkTerm(item, locale) ?? metricLabel(item, locale));
  const estimated = (reading.estimated_inputs ?? []).filter(Boolean).map((item) => metricLabel(item, locale));
  const valuationHref = `/research/${encodeURIComponent(ticker)}?view=valoracion`;

  return (
    <section
      aria-label={t('research.fairValueCard.title')}
      className={`${compact ? 'surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-3.5' : 'surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4'} min-w-0`}
      data-testid="fair-value-card"
      id="valor-justo"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-400">{t('research.fairValueCard.title')}</h2>
        <Badge variant={hasValue && reading.publishable && !reading.stale ? 'default' : 'outline'}>{status}</Badge>
      </div>

      {hasValue ? (
        <p className="mt-2.5 text-2xl font-bold tracking-tight tabular-nums text-gray-100">{valueText}</p>
      ) : (
        <p className="mt-2.5 text-sm font-semibold text-amber-200">{t('research.fairValueCard.noValue')}</p>
      )}

      {/* Procedencia honesta como en CanonicalFairValueInline (A14 N-2/A15):
          un valor justo es INFERIDO y su ausencia SIN_DATOS; esta tarjeta
          solo decía Publicable/Orientativo, sin procedencia. */}
      <p className="mt-1 text-xs text-gray-400">
        <span className="font-medium text-gray-300">{hasValue ? t('researchShared.canonicalFairValue.provInferred') : t('researchShared.canonicalFairValue.provNoData')}</span>
        {hasValue ? <> · {sourceLabel}</> : null}
      </p>
      {hasValue && /valor esperado/i.test(reading.label) ? (
        <p className="mt-1 text-xs leading-5 text-gray-500" data-testid="fair-value-expected-note">{t('research.fairValueCard.expectedValueNote')}</p>
      ) : null}
      <p className="mt-0.5 text-xs text-gray-500">
        {reading.as_of
          ? t('research.fairValueCard.asOf', { date: formatMarketDate(reading.as_of) })
          : t('research.fairValueCard.noDate')}
      </p>

      {estimated.length ? (
        <p className="mt-1 text-xs leading-5 text-amber-200/90">
          {t('research.fairValueCard.estimatedInputs', { list: estimated.join(', ') })}
        </p>
      ) : null}
      <FairValueWarnings label={t('research.fairValueCard.warnings')} warnings={reading.warnings} />

      {!hasValue && reading.reason ? (
        <p className="mt-2 text-xs leading-5 text-gray-400">
          {t('research.fairValueCard.whyNoValue', { reason: reading.reason })}
        </p>
      ) : null}
      {!hasValue && missing.length ? (
        <p className="mt-1 text-xs leading-5 text-gray-400">
          {t('research.fairValueCard.missingInputs', { list: missing.join(', ') })}
        </p>
      ) : null}

      <p className="mt-3 border-t border-gray-700/40 pt-2.5 text-xs leading-5 text-gray-500">
        {t('research.fairValueCard.precedence', { text: precedence })}
      </p>
      <Link className="mt-1 inline-flex min-h-11 items-center text-xs font-medium text-teal-300 transition-colors hover:text-teal-200 sm:min-h-0" href={valuationHref}>
        {t('research.fairValueCard.viewValuation')}
      </Link>
    </section>
  );
}
