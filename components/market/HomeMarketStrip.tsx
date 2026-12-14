import Link from 'next/link';

import { getMarketIndicesResult } from '@/lib/actions/market.actions';
import { MarketIndicesGrid } from '@/components/market/MarketIndicesGrid';
import { InfoTip } from '@/components/ui/info-tip';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';

/**
 * Contexto de mercado del inicio, tras «Qué ha cambiado». Cabecera mínima:
 * título, fuente visible, una sola (i) con el detalle del corte y enlace al screener con área
 * táctil de 44 px. Sin frases explicativas (ruido, Nicolás 2026-12-13):
 * cada índice lleva su fecha y hora de corte junto al nombre.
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
            <div className="mb-1 flex items-center justify-between gap-x-3">
                <h2 id="home-market-title" className="flex min-w-0 flex-wrap items-baseline gap-x-2">
                    <span className="text-xs font-semibold uppercase tracking-[0.12em] text-gray-400">
                        {t('home.market.title')}
                    </span>
                    <span className="text-xs font-normal text-gray-500">{t('home.market.source')}</span>
                    <InfoTip label={t('home.market.title')}><p>{t('home.market.note')}</p></InfoTip>
                </h2>
                <Link
                    href="/screener"
                    className="inline-flex min-h-11 shrink-0 items-center rounded-md px-2 text-sm font-medium text-teal-300 hover:text-teal-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
                >
                    {t('home.market.openScreener')}
                </Link>
            </div>

            <MarketIndicesGrid error={result.error} fmt={fmt} indices={result.data} locale={locale} t={t} />
        </section>
    );
}
