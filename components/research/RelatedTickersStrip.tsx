import Link from 'next/link';
import { relatedTickerView, type RelatedTicker } from '@/lib/news-related-tickers';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const TONE: Record<string, string> = {
  up: 'text-emerald-300',
  down: 'text-red-300',
  flat: 'text-gray-300',
  none: 'text-gray-500',
};

/** Tira «tickers relacionados» de una noticia: ultimo cierre y variacion del dia. */
export function RelatedTickersStrip({ items, locale = 'es' }: { items?: RelatedTicker[] | null; locale?: Locale }) {
  if (!items || items.length === 0) return null;
  const t = createTranslator(locale);
  return (
    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-label={t('research.relatedTickers.aria')} data-testid="related-tickers">
      {items.map((item) => {
        const view = relatedTickerView(item, locale);
        // El backend manda [principal, ...relacionadas, ...ETFs] con
        // `primary` en la principal: sin rotularla, la tira atribuía el
        // titular a todas por igual (o a la primera que se leyera).
        const role = item.primary ? t('research.relatedTickers.primary') : t('research.relatedTickers.related');
        return (
          <li key={item.ticker} title={view.title} data-primary={item.primary ? 'true' : undefined} className="flex items-center gap-1.5">
            <span className={item.primary ? 'font-semibold text-teal-300' : 'text-gray-500'}>{role}</span>
            {view.isEtf ? (
              view.href ? (
                <a href={view.href} rel="noopener noreferrer" target="_blank" aria-label={`${view.ticker} (${t('research.relatedTickers.external')})`} className="inline-flex min-h-[44px] min-w-[44px] items-center gap-0.5 font-medium text-sky-300 hover:text-sky-200 sm:min-h-0 sm:min-w-0">{view.ticker}<span aria-hidden="true" className="text-[0.85em]">↗</span></a>
              ) : (
                <span className="font-medium text-sky-300">{view.ticker}</span>
              )
            ) : (
              <Link prefetch={false} href={view.href} className="inline-flex min-h-[44px] min-w-[44px] items-center font-medium text-gray-200 hover:text-teal-200 sm:min-h-0 sm:min-w-0">{view.ticker}</Link>
            )}
            <span className="text-gray-400">{view.priceText}</span>
            <span className={TONE[view.tone]}>{view.changeText}</span>
            {view.dateText ? <span className="text-gray-500">{t('research.relatedTickers.close', { date: view.dateText })}</span> : null}
          </li>
        );
      })}
    </ul>
  );
}
