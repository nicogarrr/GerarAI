import Link from 'next/link';

import { isValidCurrencyCode, createFormatters, marginOfSafetyDisplay } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import { canShowThesisText, type ThesisTextVersion } from '@/components/research/ThesisSummary';

type DecisionThesis = ThesisTextVersion & {
  rating?: string | null;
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
}: {
  thesis: DecisionThesis;
  model: { publishable: boolean } | null | undefined;
  currency?: string | null;
  locale?: Locale;
  /** Variante de una pantalla para móvil: veredicto y cifras, sin listas. */
  compact?: boolean;
  ticker?: string;
}) {
  if (!canShowThesisText(thesis, model)) return null;
  const t = createTranslator(locale);
  const fmt = createFormatters(locale);
  const money = (value: string | null | undefined) => {
    if (value == null || !isValidCurrencyCode(currency)) return fmt.na;
    return fmt.formatMoney(value, currency);
  };
  const expected = money(thesis.expected_value);
  const price = money(thesis.current_price);
  const margin = thesis.margin_of_safety != null
    ? marginOfSafetyDisplay(thesis.margin_of_safety, thesis.base_value, locale)
    : fmt.na;
  const rating = thesis.rating && RATING_KEYS[thesis.rating]
    ? t(RATING_KEYS[thesis.rating])
    : thesis.rating?.replaceAll('_', ' ') ?? null;
  const catalysts = (thesis.catalysts ?? []).map(text).filter((item): item is string => Boolean(item)).slice(0, 3);
  const invalidations = (thesis.invalidation_criteria ?? []).map(text).filter((item): item is string => Boolean(item)).slice(0, 3);
  const reviewed = thesis.created_at ? fmt.formatMarketDate(thesis.created_at) : null;

  return (
    <section
      aria-label={t('research.thesisDecision.title')}
      className="mt-4 rounded-lg border border-teal-900/50 bg-teal-950/10 p-4"
      data-testid="thesis-decision-card"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-teal-100">{t('research.thesisDecision.title')}</h3>
        {rating ? <span className="text-sm font-medium text-gray-100">{rating}</span> : null}
      </div>
      <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-xs text-gray-500">{t('research.thesisDecision.expected')}</dt>
          <dd className="font-medium tabular-nums text-gray-100">{expected}</dd>
        </div>
        <div>
          <dt className="text-xs text-gray-500">{t('research.thesisDecision.price')}</dt>
          <dd className="font-medium tabular-nums text-gray-100">{price}</dd>
        </div>
        <div>
          <dt className="text-xs text-gray-500">{t('research.thesisDecision.margin')}</dt>
          <dd className="font-medium tabular-nums text-gray-100">{margin}</dd>
        </div>
      </dl>
      {!compact && catalysts.length > 0 ? (
        <div className="mt-3 text-sm">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">{t('research.thesisDecision.catalysts')}</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-gray-300">
            {catalysts.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      ) : null}
      {!compact && invalidations.length > 0 ? (
        <div className="mt-3 text-sm">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">{t('research.thesisDecision.invalidation')}</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-gray-300">
            {invalidations.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      ) : null}
      {compact ? (
        ticker ? (
          <Link
            className="mt-2 inline-flex min-h-11 items-center text-xs font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0"
            href={`/research/${encodeURIComponent(ticker)}?view=tesis`}
          >
            {t('research.thesisDecision.open')} →
          </Link>
        ) : null
      ) : (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
          {reviewed ? (
            <p className="text-gray-500">{t('research.thesisDecision.reviewed', { date: reviewed })}</p>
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
