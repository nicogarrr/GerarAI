import Link from 'next/link';

import FairValueWarnings from '@/components/research/FairValueWarnings';
import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import { createFormatters, isValidCurrencyCode } from '@/lib/format';
import { frameworkTerm } from '@/lib/research/framework-terms';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { isExpectedValueLabel, valuationSummaryText } from '@/lib/research/valuation-copy';
import { metricLabel } from '@/lib/research/metric-labels';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import { sameTargetUnit } from '@/lib/analyst-target-currency';
import { assessSafetyMargin, boundedSafetyMargin, safetyMarginPercentDigits } from '@/lib/research/valuation-summary';
import { assessFairValueCoherence, coherenceText } from '@/lib/research/model-coherence';
import { canonicalFairValueQuarantined } from '@/lib/research/valuation-display';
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
  livePrice = null,
  liveCurrency = null,
  priceObservation = null,
}: {
  /** null = la lectura falló; no se pinta una tarjeta vacía que parezca «sin dato». */
  reading: CanonicalFairValue | null;
  ticker: string;
  locale?: Locale;
  compact?: boolean;
  /** Precio vivo para el margen de 1 segundo; solo se compara si divisa y
   *  unidad coinciden con las de la cifra (GBp ≠ GBP, ADR ≠ ordinaria). */
  livePrice?: number | null;
  liveCurrency?: string | null;
  priceObservation?: string | null;
}) {
  const t = createTranslator(locale);
  if (!reading) return null;

  const { formatMarketDate, formatNumber, formatPercent, formatPrice } = createFormatters(locale);
  const rawHasValue = typeof reading.value === 'number' && Number.isFinite(reading.value) && reading.value > 0;
  // Cuarentena general: extremo no publicable (aviso de banda del motor)
  // no pinta cifra, rango ni el aviso con el ratio dentro; sí el motivo.
  const warning = reading.plausibility_warning;
  const [low, high] = warning?.band ?? [];
  const validBand = warning?.band?.length === 2 && Number.isFinite(low) && Number.isFinite(high) && low > 0 && low < high;
  const plausibilityMessage = warning
    ? locale === 'es'
      ? warning.message_es
      : warning.code === 'fair_value_far_from_price' && validBand
        ? t('research.fairValueCard.plausibilityBand', { low: formatNumber(low), high: formatNumber(high) })
        : t('research.fairValueCard.plausibilityGeneric')
    : null;
  const quarantined = canonicalFairValueQuarantined(reading);
  const hasValue = rawHasValue && !quarantined;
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
  const sourceLabel = valuationSummaryText(fairValueLabelText(reading.label, locale), locale);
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
  const assumptionsHref = `${valuationHref}#supuestos`;
  // Rango de escenarios de la misma fuente que la cifra (backend): sin
  // ambos extremos positivos y ordenados no se pinta rango alguno. Sin
  // cifra publicable el rango del backend se muestra igual, etiquetado
  // como estimado: es lo único que hay y no se inventa un punto central.
  const range = !quarantined && reading.scenario_range
    && Number.isFinite(reading.scenario_range.low) && Number.isFinite(reading.scenario_range.high)
    && reading.scenario_range.low > 0 && reading.scenario_range.low < reading.scenario_range.high
    ? reading.scenario_range
    : null;
  const money = (value: number) => reading.currency && isValidCurrencyCode(reading.currency)
    ? formatPrice(value, reading.currency)
    : formatNumber(value, { maximumFractionDigits: 2 });
  // Margen con la MISMA definición y el MISMO redondeo (1 decimal) que el
  // resumen de valoración y la tesis: entero aquí daba «+19 %» junto al
  // «18,6 %» del bloque vecino para la misma cifra (auditoría 5ab72dc7).
  // Usa el motivo de la misma guarda que calcula el margen. Estar dentro
  // de la banda general no basta si el valor es como mucho la mitad del precio.
  const marginComparable = hasValue && livePrice !== null && Number.isFinite(livePrice) && livePrice > 0
    && sameTargetUnit(reading.currency, liveCurrency);
  const marginAssessment = marginComparable
    ? assessSafetyMargin(livePrice, liveCurrency, {
        value: reading.value, currency: reading.currency ?? null, label: reading.label,
        as_of: reading.as_of, publishable: reading.publishable, stale: reading.stale,
      })
    : null;
  const margin = marginAssessment?.value ?? null;
  const marginReason = marginAssessment?.reason;
  const marginNotice = marginReason === 'outside-band' ? 'researchShared.valuationSummary.marginOutOfBand'
    : marginReason === 'below-signal-floor' ? 'researchShared.valuationSummary.marginBelowSignalFloor'
    : marginReason === 'not-publishable' ? 'researchShared.valuationSummary.marginNotPublishable'
    : null;
  // Frescura en días junto a la fecha: «20 nov» no dice si es de ayer o de
  // hace medio año sin hacer la cuenta.
  const ageDays = reading.as_of
    ? Math.floor((Date.now() - Date.parse(`${reading.as_of}T00:00:00Z`)) / 86_400_000)
    : null;
  const ageText = ageDays === null || !Number.isFinite(ageDays) || ageDays < 0
    ? null
    : ageDays === 0
      ? t('research.fairValueCard.ageToday')
      : ageDays === 1
        ? t('research.fairValueCard.ageOneDay')
        : t('research.fairValueCard.ageDays', { days: ageDays });
  // «Confianza» sin inventar un %: se deriva de lo que la lectura declara
  // (publicable, vigente, sin inputs estimados ni avisos) o se dice limitada.
  const warningsCount = Array.isArray(reading.warnings) ? reading.warnings.length : 0;
  const solidBasis = hasValue && reading.publishable && !reading.stale
    && estimated.length === 0 && warningsCount === 0;
  // Coherencia visible (no solo tras la (i)): confianza derivada con sus
  // motivos, retraso y discrepancia cifra↔rango declarada si la hay.
  const coherence = assessFairValueCoherence(reading);
  const ct = coherenceText(locale);
  const confidenceLabel = ct[coherence.confidence];
  const reasonList = coherence.reasons.map((r) => ct.reasons[r]).join(' · ');

  return (
    <section
      aria-label={t('research.fairValueCard.title')}
      className={`${compact ? 'surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-3.5' : 'surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4'} min-w-0`}
      data-testid="fair-value-card"
      id="valor-justo"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100">{t('research.fairValueCard.title')}<InfoTip label={t('research.fairValueCard.title')}>{hasValue && isExpectedValueLabel(reading.label) ? <p data-testid="fair-value-expected-note">{t('research.fairValueCard.expectedValueNote')}</p> : null}{hasValue ? <p>{solidBasis ? t('research.fairValueCard.basisStrong') : t('research.fairValueCard.basisLimited')}</p> : null}{!hasValue && (reading.reason || quarantined) ? <p>{t('research.fairValueCard.whyNoValue', { reason: reading.reason ?? t('researchShared.canonicalFairValue.quarantineReason') })}</p> : null}{!hasValue && missing.length ? <p>{t('research.fairValueCard.missingInputs', { list: missing.join(', ') })}</p> : null}{!hasValue ? <p>{t('research.fairValueCard.noValueHint')}</p> : null}<p>{t('research.fairValueCard.precedence', { text: precedence })}</p></InfoTip></h2>
        {/* Sin cifra el titular ya lo dice: la insignia «Sin dato» lo repetía. */}
        {hasValue ? <Badge variant={reading.publishable && !reading.stale ? 'default' : 'outline'}>{status}</Badge> : null}
      </div>

      {hasValue ? (
        <p className="mt-2.5 text-3xl sm:text-4xl font-bold tracking-tight tabular-nums text-gray-50">≈ {valueText}</p>
      ) : (
        <p className="mt-2 text-base font-semibold text-gray-200">{t('research.fairValueCard.noValue')}</p>
      )}

      {quarantined ? (
        <p className="mt-1 text-sm leading-6 text-gray-300" data-testid="fair-value-quarantine">
          {t('researchShared.canonicalFairValue.quarantineReason')}
        </p>
      ) : null}
      {range ? (
        <p className="mt-1 text-sm tabular-nums text-gray-400" data-testid="fair-value-range">
          {t('research.fairValueCard.range', { low: money(range.low), high: money(range.high) })}
          {!hasValue ? <>{' · '}<span className="font-medium text-gray-300">{t('researchShared.canonicalFairValue.provInferred')}</span></> : null}
        </p>
      ) : null}
      {hasValue && (reading.base_value || reading.expected_value) ? (() => {
        // El titular YA es el esperado ponderado cuando existe: repetir
        // «Esperado 197 · Base 180» bajo un «≈ 197» se leía como dos
        // valores justos rivales. Solo se nombran las cifras de la misma
        // corrida que difieren del titular; la base se declara escenario,
        // no un segundo valor justo.
        const differsFromHeadline = (value: number | null | undefined) =>
          typeof value === 'number' && Number.isFinite(value) && value > 0
          && Math.abs(value - (reading.value as number)) > 0.001 * Math.max(Math.abs(value), Math.abs(reading.value as number));
        const showExpected = differsFromHeadline(reading.expected_value);
        const showBase = differsFromHeadline(reading.base_value);
        if (!showExpected && !showBase) return null;
        return (
          <p className="mt-1 text-sm tabular-nums text-gray-400" data-testid="fair-value-base-expected">
            {showExpected && showBase
              ? t('research.fairValueCard.baseExpected', {
                  expected: money(reading.expected_value as number),
                  base: money(reading.base_value as number),
                })
              : showBase
                ? t('research.fairValueCard.baseOnly', { base: money(reading.base_value as number) })
                : t('research.fairValueCard.expectedOnly', { expected: money(reading.expected_value as number) })}
          </p>
        );
      })() : null}
      {marginNotice ? (
        <p className="mt-1 text-sm leading-6 text-gray-400"
          data-testid={marginReason === 'below-signal-floor' ? 'fair-value-margin-below-signal-floor' : 'fair-value-margin-out-of-band'}>
          {t(marginNotice)}
        </p>
      ) : null}
      {margin !== null && livePrice !== null ? (
        <p className="mt-1 text-base font-semibold tabular-nums text-gray-100" data-testid="fair-value-margin">
          {t('research.fairValueCard.marginVsPrice', {
            price: money(livePrice),
            pct: `${boundedSafetyMargin(margin).capped ? '≤ ' : ''}${formatPercent(boundedSafetyMargin(margin).value, { digits: safetyMarginPercentDigits(boundedSafetyMargin(margin).value), signDisplay: 'always' })}`,
          })}
          {priceObservation ? <span className="block text-sm font-normal text-gray-400">{priceObservation}</span> : null}
        </p>
      ) : null}

      {/* Procedencia honesta como en CanonicalFairValueInline (A14 N-2/A15):
          un valor justo es INFERIDO y su ausencia SIN_DATOS; esta tarjeta
          solo decía Publicable/Orientativo, sin procedencia. */}
      {/* Sin cifra, el titular ya dice que no hay valor justo: repetirlo
          como código interno (SIN_DATOS) no aporta y ensucia la decisión. */}
      {hasValue ? (
        <p className="mt-1 text-sm text-gray-400">
          <span className="font-medium text-gray-300">{t('researchShared.canonicalFairValue.provInferred')}</span>
          {' · '}{sourceLabel}
        </p>
      ) : null}
      {hasValue || reading.as_of ? (
        <p className="mt-0.5 text-sm text-gray-500">
          {reading.as_of
            ? t('research.fairValueCard.asOf', { date: formatMarketDate(reading.as_of) })
              + (ageText ? ` · ${ageText}` : '')
            : t('research.fairValueCard.noDate')}
        </p>
      ) : null}

      {hasValue ? (
        <p className="mt-1 min-w-0 text-sm leading-6 text-gray-300 [overflow-wrap:anywhere]" data-testid="fair-value-coherence">
          <span className="font-medium text-gray-100">{ct.confidence}: {confidenceLabel}</span>
          {!compact && reasonList ? <span className="text-gray-400">{' · '}{reasonList}</span> : null}
          {!compact && coherence.rangeWidthPct !== null ? (
            <span className="block text-gray-400">{ct.rangeWidth(formatPercent(coherence.rangeWidthPct, { digits: 0, fromRatio: false }))}</span>
          ) : null}
        </p>
      ) : null}
      {!quarantined && coherence.discrepancy ? (
        <p className="mt-1 min-w-0 text-sm leading-6 text-gray-400 [overflow-wrap:anywhere]" data-testid="fair-value-discrepancy">{ct.discrepancy}</p>
      ) : null}

      {estimated.length ? (
        <p className="mt-1 text-sm leading-6 text-gray-300">
          {t('research.fairValueCard.estimatedInputs', { list: estimated.join(', ') })}
        </p>
      ) : null}
      <FairValueWarnings label={t('research.fairValueCard.warnings')} warnings={reading.warnings} />
      {hasValue && !quarantined && plausibilityMessage ? (
        <p className="mt-1 text-sm leading-6 text-gray-300/90" data-testid="fair-value-plausibility-warning">
          {t('research.fairValueCard.plausibilityWarning', { message: plausibilityMessage })}
        </p>
      ) : null}

      <span className="mt-1 flex flex-wrap gap-x-4">
        <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 transition-colors hover:text-teal-200" href={assumptionsHref}>
          {t('research.fairValueCard.viewAssumptions')}
        </Link>
        <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 transition-colors hover:text-teal-200" href={`${valuationHref}#valoracion`}>
          {t('research.fairValueCard.viewValuation')}
        </Link>
        <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 transition-colors hover:text-teal-200" href={`/research/${encodeURIComponent(ticker)}#thesis-history`}>
          {t('research.fairValueCard.viewHistory')}
        </Link>
      </span>
    </section>
  );
}
