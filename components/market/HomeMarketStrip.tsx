import Link from 'next/link';

import { getMarketIndicesResult } from '@/lib/actions/market.actions';
import { MarketIndicesGrid } from '@/components/market/MarketIndicesGrid';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';

/**
 * Contexto de mercado del inicio. La rejilla reutilizable pinta solo lo que
 * devuelve el backend; aquí se añade la cabecera y el enlace al screener.
 */
export default async function HomeMarketStrip() {
    const [t, fmt, locale, result] = await Promise.all([
        getT(),
        getFormat(),
        getLocale(),
        getMarketIndicesResult(),
    ]);

    return (
        <section aria-labelledby="home-market-title" className="min-w-0">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="home-market-title" className="text-xs font-semibold uppercase tracking-[0.12em] text-gray-400">
                        {t('home.market.title')}
                    </h2>
                    <p className="mt-1 text-xs text-gray-500">{t('home.market.subtitle')}</p>
                </div>
                <Link
                    href="/screener"
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                >
                    {t('home.market.openScreener')}
                </Link>
            </div>

            <MarketIndicesGrid error={result.error} fmt={fmt} indices={result.data} locale={locale} t={t} />
        </section>
    );
}
