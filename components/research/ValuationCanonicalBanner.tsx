import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { createFormatters, isValidCurrencyCode } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { blockerLabel, canonicalFairValueQuarantined } from '@/lib/research/valuation-display';
import { assessSafetyMargin, boundedSafetyMargin, safetyMarginPercentDigits } from '@/lib/research/valuation-summary';

/**
 * Reconciliación Resumen ↔ Valoración cuando la corrida del motor está
 * bloqueada o no es publicable. Una sola cifra: la canónica que ya pinta el
 * Resumen (misma fuente, fecha, estado, base/esperado y margen), con la
 * explicación de por qué convive con un motor bloqueado. Si la canónica es
 * orientativa, antigua, está en cuarentena o no existe, se dice y no se
 * presenta como oficial ni da margen: antes este banner pintaba la cifra
 * retenida en el Resumen como «Valor justo» a secas, sin reconciliar.
 */
export function ValuationCanonicalBanner({
  canonical,
  locale = 'es',
  price = null,
  priceCurrency = null,
}: {
  canonical: CanonicalFairValue | null;
  locale?: Locale;
  /** Precio de la corrida bloqueada, para el mismo margen que el Resumen. */
  price?: number | null;
  priceCurrency?: string | null;
}) {
  const t = createTranslator(locale);
  const fmt = createFormatters(locale);
  if (!canonical) return null;
  const quarantined = canonicalFairValueQuarantined(canonical);
  const hasValue = !quarantined && typeof canonical.value === 'number'
    && Number.isFinite(canonical.value) && canonical.value > 0;
  const money = (value: number) => canonical.currency && isValidCurrencyCode(canonical.currency)
    ? fmt.formatPrice(value, canonical.currency)
    : fmt.formatNumber(value, { maximumFractionDigits: 2 });
  const margin = hasValue && price !== null
    ? assessSafetyMargin(price, priceCurrency ?? canonical.currency ?? null, {
        value: canonical.value, currency: canonical.currency ?? null, label: canonical.label,
        as_of: canonical.as_of, publishable: canonical.publishable, stale: canonical.stale,
      }).value
    : null;
  const blockers = (canonical.publication_blockers ?? []).filter(Boolean);
  return (
    <section className="rounded-lg border border-gray-800 bg-surface-1 p-4" data-testid="valuation-canonical-fair-value">
      <h2 className="text-sm font-semibold text-gray-100">{t('research.informe.fairValue')}</h2>
      {hasValue ? (
        <CanonicalFairValueInline
          asOf={canonical.as_of}
          currency={canonical.currency}
          label={canonical.label}
          locale={locale}
          publishable={canonical.publishable}
          stale={canonical.stale}
          value={canonical.value}
          warnings={canonical.warnings}
        />
      ) : (
        <p className="mt-1 text-sm font-semibold text-gray-200">{t('research.fairValueCard.noValue')}</p>
      )}
      {hasValue && (canonical.base_value || canonical.expected_value) ? (
        <p className="mt-1 text-sm tabular-nums text-gray-400" data-testid="valuation-canonical-base-expected">
          {t('research.fairValueCard.baseExpected', {
            expected: canonical.expected_value ? money(canonical.expected_value) : t('research.shareholderIrr.notAvailable'),
            base: canonical.base_value ? money(canonical.base_value) : t('research.shareholderIrr.notAvailable'),
          })}
        </p>
      ) : null}
      {margin !== null && price !== null ? (
        <p className="mt-1 text-sm tabular-nums text-gray-300" data-testid="valuation-canonical-margin">
          {t('research.ficha.canonicalMargin', {
            price: money(price),
            pct: `${boundedSafetyMargin(margin).capped ? '≤ ' : ''}${fmt.formatPercent(boundedSafetyMargin(margin).value, { digits: safetyMarginPercentDigits(boundedSafetyMargin(margin).value), signDisplay: 'always' })}`,
          })}
        </p>
      ) : null}
      <p className="mt-2 text-sm leading-6 text-gray-400">
        {hasValue ? t('research.ficha.canonicalSameAsSummary') : t('research.ficha.canonicalNoValue')}
        {quarantined ? <> {t('researchShared.canonicalFairValue.quarantineReason')}</> : null}
        {!quarantined && canonical.reason ? <> {canonical.reason}</> : null}
      </p>
      {hasValue && !canonical.publishable ? (
        <p className="mt-1 text-sm leading-6 text-gray-300" data-testid="valuation-canonical-indicative">
          {t('research.ficha.canonicalIndicative')}
          {blockers.length ? <> {t('research.ficha.blockers', { list: blockers.map((id) => blockerLabel(id, locale)).join('; ') })}</> : null}
        </p>
      ) : null}
      {hasValue && canonical.publishable && canonical.stale ? (
        <p className="mt-1 text-sm leading-6 text-gray-300" data-testid="valuation-canonical-stale">
          {t('research.ficha.canonicalStale')}
        </p>
      ) : null}
    </section>
  );
}
