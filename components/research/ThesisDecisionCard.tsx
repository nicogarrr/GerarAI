import Link from 'next/link';

import { isValidCurrencyCode, createFormatters, marginOfSafetyDisplay } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import { canShowThesisText, type ThesisTextVersion } from '@/components/research/ThesisSummary';
import CashBurnVerdict from '@/components/research/CashBurnVerdict';
import { cashBurnEvidenceFromThesis, isCashBurn } from '@/lib/research/cash-burn';

type DecisionThesis = ThesisTextVersion & {
  rating?: string | null;
  valuation_basis?: unknown;
  current_price?: string | null;
  expected_value?: string | null;
  base_value?: string | null;
  margin_of_safety?: string | null;
  catalysts?: unknown[] | null;
  invalidation_criteria?: unknown[] | null;
};

function text(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (value && typeof value === 'object') {
    const label = (value as { label?: unknown }).label;
    return typeof label === 'string' && label.trim() ? label.trim() : null;
  }
  return null;
}

function catalystText(value: unknown, estimatedLabel: string, formatDate: (value: string) => string): string | null {
  const label = text(value);
  if (!label) return null;
  if (!value || typeof value !== 'object') return label;
  const item = value as { date?: unknown; estimated?: unknown };
  const date = typeof item.date === 'string' && item.date.trim() ? item.date.trim() : null;
  const suffix = item.estimated === true ? ` · ${estimatedLabel}` : '';
  return date ? `${label} · ${formatDate(date)}${suffix}` : label;
}

/**
 * Tarjeta decisional de la tesis: veredicto, valor esperado, margen,
 * catalizadores y regla de invalidación en una sola vista. Solo usa lo que ya
 * está persistido; si una cifra no es publicable, no la inventa.
 */
export function ThesisDecisionCard({
  thesis,
  model,
  currency,
  locale = DEFAULT_LOCALE,
  compact = false,
  ticker,
  livePrice = null,
}: {
  thesis: DecisionThesis;
  model: { publishable: boolean } | null | undefined;
  currency?: string | null;
  locale?: Locale;
  /** Variante de una pantalla para móvil: veredicto y cifras, sin listas. */
  compact?: boolean;
  ticker?: string;
  /**
   * Cotización viva de la cabecera (misma lectura). Si llega y su divisa es la
   * de la ficha, «Precio actual» es esta y el margen se recalcula con ella; si
   * no, la tarjeta rotula el precio y el margen como de la tesis, con su fecha.
   */
  livePrice?: { price: number; currency: string } | null;
}) {
  if (!canShowThesisText(thesis, model)) return null;
  const t = createTranslator(locale);
  // Quema de caja: veredicto del motor. Aunque la fila traiga valor esperado, margen o rating, no se pintan.
  if (isCashBurn(thesis.status)) {
    return (
      <div className="mt-4" data-testid="thesis-decision-cash-burn">
        <CashBurnVerdict evidence={cashBurnEvidenceFromThesis(thesis)} headingAs="h3" locale={locale} ticker={ticker ?? ''} />
        <p className="mt-3 text-xs text-gray-500">{t('research.thesisDecision.disclaimerShort')}</p>
      </div>
    );
  }
  const fmt = createFormatters(locale);
  const money = (value: string | null | undefined) => {
    if (value == null || !isValidCurrencyCode(currency)) return fmt.na;
    return fmt.formatMoney(value, currency);
  };
  const expected = money(thesis.expected_value);
  // `created_at` es la fecha de GENERACIÓN de la versión, no de revisión:
  // la tarjeta la rotulaba «Última revisión» y contradecía su propia nota
  // («Al generar la tesis…», misma fecha). Se renombra la clave a `generated`.
  const generated = thesis.created_at ? fmt.formatMarketDate(thesis.created_at) : null;
  const live = livePrice && Number.isFinite(livePrice.price) && livePrice.price > 0
    && isValidCurrencyCode(currency) && livePrice.currency.toUpperCase() === currency.toUpperCase()
    ? livePrice
    : null;
  const expectedNumber = thesis.expected_value != null ? Number(thesis.expected_value) : NaN;
  const thesisPrice = money(thesis.current_price);
  const thesisMargin = thesis.margin_of_safety != null
    ? marginOfSafetyDisplay(thesis.margin_of_safety, thesis.base_value, locale)
    : fmt.na;
  // Margen estándar (V - P) / V (misma fórmula que el motor) con el precio vivo.
  const liveMargin = live && Number.isFinite(expectedNumber) && expectedNumber > 0
    ? marginOfSafetyDisplay((expectedNumber - live.price) / expectedNumber, expectedNumber, locale)
    : null;
  const price = live ? fmt.formatMoney(live.price, live.currency) : thesisPrice;
  const margin = live ? (liveMargin ?? fmt.na) : thesisMargin;
  const priceLabel = live
    ? t('research.thesisDecision.price')
    : generated ? t('research.thesisDecision.priceAtThesis', { date: generated }) : t('research.thesisDecision.priceThesis');
  const marginLabel = live || !generated
    ? t('research.thesisDecision.margin')
    : t('research.thesisDecision.marginAtThesis', { date: generated });
  const thesisSnapshotNote = live && generated && thesisPrice !== price
    ? t('research.thesisDecision.snapshotNote', { date: generated, price: thesisPrice, margin: thesisMargin })
    : null;
  const rating = thesis.rating && RATING_KEYS[thesis.rating]
    ? t(RATING_KEYS[thesis.rating])
    : thesis.rating?.replaceAll('_', ' ') ?? null;
  const catalysts = (thesis.catalysts ?? [])
    .map((item) => catalystText(item, t('research.memo.estimated'), (value) => fmt.formatUserDate(value, { dateStyle: 'medium' })))
    .filter((item): item is string => Boolean(item))
    .slice(0, 3);
  const invalidations = (thesis.invalidation_criteria ?? []).map(text).filter((item): item is string => Boolean(item)).slice(0, 3);

  return (
    <section
      aria-label={t('research.thesisDecision.title')}
      className="surface-card mt-4 rounded-xl border border-teal-500/30 bg-surface-1 p-4 sm:p-5"
      data-testid="thesis-decision-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold tracking-tight text-teal-200">{t('research.thesisDecision.title')}</h3>
        {rating ? (
          <span className="inline-flex items-center rounded-full border border-teal-500/30 bg-teal-500/10 px-2.5 py-0.5 text-xs font-semibold text-teal-200">
            {rating}
          </span>
        ) : null}
      </div>
      {/* auto-fit+minmax(8rem) (patrón de PortfolioSummary): con sm:grid-cols-3
          fijo, la tarjeta gemela a xl (~297px) daba vías de ~70px y «164,69 US$"
          (99px, con NBSP no parte) se montaba sobre la celda vecina — medido en
          prod a 1280px, 3 dic 2026. Ahora la tarjeta apila las celdas cuando no
          caben 3 columnas de 128px. */}
      <dl className="mt-3 grid gap-2.5 text-sm sm:[grid-template-columns:repeat(auto-fit,minmax(8rem,1fr))]">
        <div className="rounded-lg border border-gray-700/50 bg-surface-2/50 px-3 py-2.5">
          <dt className="text-xs font-medium uppercase tracking-wider text-gray-500">{t('research.thesisDecision.expected')}</dt>
          <dd className="mt-1 text-base font-semibold tracking-tight tabular-nums text-gray-100">{expected}</dd>
        </div>
        <div className="rounded-lg border border-gray-700/50 bg-surface-2/50 px-3 py-2.5">
          <dt className="text-xs font-medium uppercase tracking-wider text-gray-500">{priceLabel}</dt>
          <dd className="mt-1 text-base font-semibold tracking-tight tabular-nums text-gray-100">{price}</dd>
        </div>
        <div className="rounded-lg border border-gray-700/50 bg-surface-2/50 px-3 py-2.5">
          <dt className="text-xs font-medium uppercase tracking-wider text-gray-500">{marginLabel}</dt>
          <dd className="mt-1 text-base font-semibold tracking-tight tabular-nums text-gray-100">{margin}</dd>
        </div>
      </dl>
      {thesisSnapshotNote ? (
        <p className="mt-2 text-xs text-gray-500" data-testid="thesis-decision-snapshot-note">{thesisSnapshotNote}</p>
      ) : null}
      {/* auto-fit+minmax(14rem): a xl la tarjeta queda a ~297px (xl:grid-cols-2
          de la zona de tesis) y md:grid-cols-2 fijo daba columnas de ~106px —
          se leía, pero cada ítem partía casi cada palabra (medido en prod a
          1280px, 3 dic 2026). Apila cuando no caben dos columnas de 224px. */}
      {!compact && (catalysts.length > 0 || invalidations.length > 0) ? (
        <div className="mt-4 grid gap-4 border-t border-gray-700/40 pt-4 md:[grid-template-columns:repeat(auto-fit,minmax(14rem,1fr))]">
          {catalysts.length > 0 ? (
            <div className="text-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">{t('research.thesisDecision.catalysts')}</p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed text-gray-300">
                {catalysts.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          ) : null}
          {invalidations.length > 0 ? (
            <div className="text-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">{t('research.thesisDecision.invalidation')}</p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed text-gray-300">
                {invalidations.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
      {/* El veredicto es investigación, no asesoramiento: el aviso va junto a
          la decisión, en la variante completa y en la compacta (la ficha y el
          ranking ya lo llevan; esta tarjeta, que es donde se lee el veredicto
          en la ficha, no lo tenía). */}
      <p className="mt-3 text-xs text-gray-500">{t('research.thesisDecision.disclaimerShort')}</p>
      {compact ? (
        ticker ? (
          <Link
            className="mt-3 inline-flex min-h-11 items-center text-xs font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0"
            href={`/research/${encodeURIComponent(ticker)}?view=tesis`}
          >
            {t('research.thesisDecision.open')} →
          </Link>
        ) : null
      ) : (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-700/40 pt-3 text-xs">
          {generated ? (
            <p className="text-gray-500">{t('research.thesisDecision.generated', { date: generated })}</p>
          ) : (
            <span />
          )}
          <Link
            className="inline-flex min-h-11 items-center font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0"
            href="/track-record"
          >
            {t('research.trackRecordPage.link')} →
          </Link>
        </div>
      )}
    </section>
  );
}
