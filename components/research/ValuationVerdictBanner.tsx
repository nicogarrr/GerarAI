import Link from 'next/link';

import { Badge } from '@/components/ui/badge';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import type { Locale } from '@/lib/i18n/locale';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { valuationVerdict, type ValuationVerdictKind } from '@/lib/research/valuation-verdict';
import { frameworkTerm } from '@/lib/research/framework-terms';
import { metricLabel } from '@/lib/research/metric-labels';

const KIND_KEY = {
  barata: 'research.verdictBanner.cheap',
  razonable: 'research.verdictBanner.fair',
  cara: 'research.verdictBanner.expensive',
  sin_datos: 'research.verdictBanner.noData',
} as const;

const BADGE_CLASS: Record<ValuationVerdictKind, string> = {
  barata: 'border-teal-400/40 bg-teal-400/10 text-teal-200',
  razonable: 'border-gray-700/70 bg-surface-2/90 text-gray-200',
  cara: 'border-amber-400/40 bg-amber-400/10 text-amber-200',
  sin_datos: 'border-gray-700/70 bg-surface-2/90 text-gray-300',
};

/**
 * Veredicto de valoración en una frase, en la parte superior de la ficha
 * (encima de la tarjeta de valor justo, dentro del panel de vistazo rápido).
 *
 * «Cara / razonable / barata» con la distancia en % respecto al valor
 * estimado y una frase de porqué. No es una señal de compra/venta ni un
 * veredicto técnico: solo compara el precio en vivo con el valor intrínseco
 * del modelo propio, y lo dice explícitamente para no confundirlo con el
 * consenso de analistas (que vive en su propia fila, más abajo).
 *
 * Sin datos suficientes no se deja la ficha vacía: se dice en lenguaje claro
 * por qué no hay veredicto (motivo del backend, p. ej. cobertura fuera de
 * US, o falta de precio en vivo). Si la lectura del valor justo falló del
 * todo (`reading` null) no se pinta nada: la tarjeta de valor justo ya
 * omite ese caso y no se duplica el mensaje de error.
 */
export function ValuationVerdictBanner({
  price,
  reading,
  ticker,
  currency,
  locale = 'es',
}: {
  /** Precio en vivo de la cabecera; null = sin precio para comparar. */
  price: number | null;
  /** Lectura canónica del valor justo; null = la lectura falló. */
  reading: CanonicalFairValue | null;
  ticker: string;
  currency?: string | null;
  locale?: Locale;
}) {
  const t = createTranslator(locale);
  if (!reading) return null;

  const { formatNumber, formatPrice, formatPercent } = createFormatters(locale);
  const fmtMoney = (value: number) =>
    currency ? formatPrice(value, currency) : formatNumber(value, { maximumFractionDigits: 2 });
  const verdict = valuationVerdict({ price, fairValue: reading.value });
  const valuationHref = `/research/${encodeURIComponent(ticker)}?view=valoracion`;
  const missing = (reading.missing_inputs ?? [])
    .filter(Boolean)
    .map((item) => frameworkTerm(item, locale) ?? metricLabel(item, locale));

  if (verdict.kind === 'sin_datos') {
    return (
      <section
        aria-label={t('research.verdictBanner.title')}
        className="rounded-xl border border-gray-700/60 bg-surface-1 p-4"
        data-testid="valuation-verdict-banner"
      >
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold text-gray-200">{t('research.verdictBanner.title')}</h2>
          <Badge className={BADGE_CLASS.sin_datos} variant="outline">
            {t('research.verdictBanner.noData')}
          </Badge>
        </div>
        <p className="mt-2 text-sm leading-6 text-gray-300">{t('research.verdictBanner.noValueTitle')}</p>
        {price === null || price <= 0 ? (
          <p className="mt-1 text-xs leading-5 text-gray-400">{t('research.verdictBanner.noPrice')}</p>
        ) : null}
        {reading.reason ? (
          <p className="mt-1 text-xs leading-5 text-gray-400">
            {t('research.fairValueCard.whyNoValue', { reason: reading.reason })}
          </p>
        ) : null}
        {missing.length ? (
          <p className="mt-1 text-xs leading-5 text-gray-400">
            {t('research.fairValueCard.missingInputs', { list: missing.join(', ') })}
          </p>
        ) : null}
        <p className="mt-2 text-xs leading-5 text-gray-500">{t('research.verdictBanner.disclaimer')}</p>
      </section>
    );
  }

  const pct = formatPercent(Math.abs(verdict.upside ?? 0), { digits: 1 });
  const valueText = fmtMoney(reading.value as number);
  const priceText = fmtMoney(price as number);
  const sourceLabel = fairValueLabelText(reading.label, locale);

  return (
    <section
      aria-label={t('research.verdictBanner.title')}
      className="rounded-xl border border-gray-700/60 bg-surface-1 p-4"
      data-testid="valuation-verdict-banner"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold text-gray-200">{t('research.verdictBanner.title')}</h2>
        <Badge className={BADGE_CLASS[verdict.kind]} variant="outline">
          {t(KIND_KEY[verdict.kind])}
        </Badge>
      </div>
      <p className="mt-2 text-sm leading-6 text-gray-100">
        {verdict.upside !== null && verdict.upside >= 0
          ? t('research.verdictBanner.below', { price: priceText, pct, value: valueText })
          : t('research.verdictBanner.above', { price: priceText, pct, value: valueText })}
      </p>
      <p className="mt-1 text-xs leading-5 text-gray-400">
        {t('research.verdictBanner.why', { source: sourceLabel })}
      </p>
      <p className="mt-2 text-xs leading-5 text-gray-500">{t('research.verdictBanner.disclaimer')}</p>
      <Link
        className="mt-1 inline-flex min-h-11 items-center text-xs font-medium text-teal-300 transition-colors hover:text-teal-200 sm:min-h-0"
        href={valuationHref}
      >
        {t('research.fairValueCard.viewValuation')}
      </Link>
    </section>
  );
}
