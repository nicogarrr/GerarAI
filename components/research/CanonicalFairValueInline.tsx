import { AlertTriangle } from 'lucide-react';

import FairValueWarnings from '@/components/research/FairValueWarnings';
import { Badge } from '@/components/ui/badge';
import { createFormatters, isValidCurrencyCode } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { fairValueLabelText, type FairValueSource } from '@/lib/portfolio/holding-signals';
import { fairValueWarnings } from '@/lib/research/fair-value-warnings';
import { plausibleUpsidePct, valuationSummaryText } from '@/lib/research/valuation-summary';
import { cn } from '@/lib/utils';

export type CanonicalProvenance = 'OFICIAL' | 'INFERIDO' | 'SIN_DATOS';

export type CanonicalFairValueInlineProps = {
  value: number | null | undefined;
  currency?: string | null;
  upsidePct?: number | null;
  upsideContextLabel?: string;
  source?: FairValueSource | null;
  label?: string | null;
  asOf?: string | null;
  publishable?: boolean;
  /** Aviso de banda de plausibilidad: la cifra no es señal publicable
   *  aunque `publishable` llegue a true (misma regla que la cobertura de
   *  cartera); sin esto la fila se pintaba firme y el contador decía 0. */
  plausibilityWarning?: boolean;
  stale?: boolean;
  /** Extremo no publicable en cuarentena: sin cifra, con motivo visible. */
  quarantined?: boolean;
  warnings?: unknown;
  provenance?: CanonicalProvenance;
  emptyLabel?: string;
  unknownCurrencyText?: string;
  compact?: boolean;
  /** Tarjeta de seguimiento: cifra principal grande y procedencia legible. */
  emphasis?: boolean;
  align?: 'left' | 'right';
  locale?: Locale;
  className?: string;
};

/**
 * Lectura compacta y unificada del valor justo canónico:
 * cifra + divisa (tabular-nums), potencial %, etiqueta de procedencia
 * (OFICIAL / INFERIDO / SIN_DATOS), fecha visible, insignia de estado
 * (Publicable / Orientativo / Desactualizado) y avisos visibles del modelo.
 */
export function CanonicalFairValueInline({
  value,
  currency = null,
  upsidePct = null,
  upsideContextLabel,
  // `source` sigue en el tipo (los llamantes lo pasan) pero ya no decide
  // la procedencia: tesis y motor son INFERIDO en ambos casos.
  label = null,
  asOf = null,
  publishable = false,
  plausibilityWarning = false,
  stale = false,
  quarantined = false,
  warnings,
  provenance,
  emptyLabel,
  unknownCurrencyText,
  compact = false,
  emphasis = false,
  align = 'left',
  locale = 'es',
  className,
}: CanonicalFairValueInlineProps) {
  const t = createTranslator(locale);
  const { formatMarketDate, formatNumber, formatPercent, formatPrice } = createFormatters(locale);

  const effectivePublishable = publishable && !plausibilityWarning;
  const rawHasValue = typeof value === 'number' && Number.isFinite(value) && value > 0;
  // Cuarentena general también en la superficie: extremo no publicable
  // (declarado por el llamador o deducido de un potencial fuera de
  // [-80 %, +400 %]) no pinta cifra ni avisos con la cifra dentro.
  const extremeUpside = !effectivePublishable && typeof upsidePct === 'number'
    && Number.isFinite(upsidePct) && plausibleUpsidePct(upsidePct) === null;
  const isQuarantined = rawHasValue && (quarantined || extremeUpside);
  const hasValue = rawHasValue && !isQuarantined;
  const warningItems = isQuarantined ? [] : fairValueWarnings(warnings);

  // Un valor justo (tesis o motor, publicable u orientativo) es una
  // estimación con base: INFERIDO, nunca OFICIAL. OFICIAL es fuente
  // primaria verificada (URL + fecha); rotular el DCF como OFICIAL lo
  // presentaba como hecho reportado (A14, datos-coherencia). El estado
  // Publicable/Orientativo ya dice si la cifra se puede publicar.
  const resolvedProvenance: CanonicalProvenance =
    provenance ?? (!hasValue ? 'SIN_DATOS' : 'INFERIDO');

  const provenanceLabel =
    resolvedProvenance === 'OFICIAL'
      ? t('researchShared.canonicalFairValue.provOfficial')
      : resolvedProvenance === 'INFERIDO'
        ? t('researchShared.canonicalFairValue.provInferred')
        : t('researchShared.canonicalFairValue.provNoData');

  const statusText = isQuarantined
    ? t('researchShared.canonicalFairValue.statusQuarantined')
    : !hasValue
    ? t('researchShared.canonicalFairValue.statusNoData')
    : !effectivePublishable
      ? t('researchShared.canonicalFairValue.statusIndicative')
      : stale
        ? t('researchShared.canonicalFairValue.statusStale')
        : t('researchShared.canonicalFairValue.statusPublishable');

  const badgeVariant: 'default' | 'outline' =
    hasValue && effectivePublishable && !stale ? 'default' : 'outline';

  // Una sola indicación donde la cifra decide (criterio 12-dic): en listas
  // (compact) la insignia solo marca la excepción (orientativo/antiguo);
  // «Publicable» es el caso normal y repetía lo que ya dice la línea de
  // procedencia. Sin cifra no hay insignia ni línea de procedencia: el
  // «Sin datos» se dice una vez, no tres (cifra + insignia + SIN_DATOS).
  const showBadge = isQuarantined || (hasValue && (!compact || !effectivePublishable || stale));

  const formattedValue = hasValue
    ? currency && isValidCurrencyCode(currency)
      ? formatPrice(value, currency)
      : unknownCurrencyText ?? formatNumber(value, { maximumFractionDigits: 2 })
    : emptyLabel ?? t('researchShared.canonicalFairValue.statusNoData');

  // Defensa en la superficie: un potencial fuera de la banda 0,2x-5x
  // ([-80 %, +400 %]) no se pinta aunque un llamador lo calcule sin guarda.
  // Potencial solo con valor publicable: junto a «Orientativo» un % de
  // margen/potencial se lee como señal decisoria de una cifra retenida.
  // Misma puerta que fairValueGapPercent/isPublishableFairValue: una tesis
  // antigua (stale) no publica margen aunque un llamador pase el % ya
  // calculado; si no, esta superficie enseñaba el potencial que la fila
  // de cartera retenía para la misma cifra.
  const hasUpside = effectivePublishable && !stale && plausibleUpsidePct(upsidePct) !== null;
  const formattedLabel = label ? valuationSummaryText(fairValueLabelText(label, locale), locale) : null;
  const dateText = asOf ? formatMarketDate(asOf) : t('researchShared.canonicalFairValue.noDate');

  return (
    <div
      className={cn(
        'min-w-0',
        align === 'right' ? 'text-right' : 'text-left',
        compact ? 'space-y-0.5 text-xs' : 'space-y-1 text-sm',
        className,
      )}
      data-testid="canonical-fair-value-inline"
    >
      <div
        className={cn(
          'flex flex-wrap items-center gap-1.5',
          align === 'right' ? 'justify-end' : 'justify-start',
        )}
      >
        <span
          className={cn(
            'font-semibold tabular-nums',
            emphasis && 'text-2xl font-bold',
            hasValue ? 'text-gray-100' : 'text-gray-400',
          )}
        >
          {formattedValue}
        </span>

        {hasUpside ? (
          <span
            className={cn(
              'tabular-nums font-medium',
              (upsidePct ?? 0) >= 0 ? 'text-good' : 'text-bad',
            )}
          >
            ({formatPercent(upsidePct ?? 0, { fromRatio: false, digits: 1, signDisplay: 'always' })}
            {upsideContextLabel ? (
              <span className="text-gray-500"> {upsideContextLabel}</span>
            ) : null}
            )
          </span>
        ) : null}

        {showBadge ? (
          <Badge variant={badgeVariant} className={emphasis ? 'px-2.5 py-1 text-sm leading-5' : 'text-xs leading-4'}>
            {statusText}
          </Badge>
        ) : null}
      </div>

      {isQuarantined ? (
        <p className={cn('leading-snug text-gray-400', emphasis ? 'text-sm' : 'text-xs')} data-testid="canonical-fair-value-quarantine">
          {t('researchShared.canonicalFairValue.quarantineReason')}
        </p>
      ) : null}

      {hasValue ? (
      <div
        className={cn(
          'flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-gray-400',
          emphasis ? 'text-sm leading-relaxed' : 'text-xs',
          align === 'right' ? 'justify-end' : 'justify-start',
        )}
      >
        <span className="font-medium text-gray-300">{provenanceLabel}</span>
        {formattedLabel ? (
          <>
            <span aria-hidden="true">·</span>
            <span>{formattedLabel}</span>
          </>
        ) : null}
        {asOf ? (
          <>
            <span aria-hidden="true">·</span>
            <span className="tabular-nums text-gray-500">{dateText}</span>
          </>
        ) : null}
        {warningItems.length > 0 ? (
          <span className="inline-flex items-center gap-1 text-gray-400">
            <AlertTriangle aria-hidden="true" className="h-3 w-3 shrink-0" />
            <span>
              {t('researchShared.canonicalFairValue.warningsCount', {
                count: formatNumber(warningItems.length, { maximumFractionDigits: 0 }),
              })}
            </span>
          </span>
        ) : null}
      </div>
      ) : null}

      {!compact && warningItems.length > 0 ? (
        <FairValueWarnings
          label={t('researchShared.fairValueModelWarnings')}
          warnings={warningItems}
        />
      ) : null}
    </div>
  );
}
