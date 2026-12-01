import Link from 'next/link';

import { getMarketIndicesResult } from '@/lib/actions/market.actions';
import { marketIndexName } from '@/lib/market/index-name';
import { marketIndexCurrency } from '@/lib/marketIndexUnit';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';

/**
 * Contexto de mercado del inicio. Solo pinta lo que devuelve el backend:
 * un índice sin precio o sin fecha se declara, nunca se rellena a cero.
 * El nivel y la variación vienen de la última vela diaria, no de una
 * cotización en vivo; la fecha de cada tarjeta lo deja explícito.
 */
export default async function HomeMarketStrip() {
    const [t, fmt, locale, result] = await Promise.all([
        getT(),
        getFormat(),
        getLocale(),
        getMarketIndicesResult(),
    ]);
    const indices = result.data.filter((item) => Number.isFinite(item.price) && item.price > 0);

    return (
        <section aria-labelledby="home-market-title" className="min-w-0">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="home-market-title" className="text-sm font-semibold uppercase tracking-wide text-gray-400">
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

            {result.error ? (
                <p className="rounded-lg border border-gray-800 bg-gray-900/40 px-3 py-4 text-sm text-gray-400">
                    {t('home.market.unavailable')}
                </p>
            ) : indices.length === 0 ? (
                <p className="rounded-lg border border-gray-800 bg-gray-900/40 px-3 py-4 text-sm text-gray-400">
                    {t('home.market.empty')}
                </p>
            ) : (
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
                    {indices.map((index) => {
                        const change = Number.isFinite(index.changePercent) ? index.changePercent : null;
                        // F152: la divisa se deriva de la unidad declarada por el
                        // backend (marketIndexCurrency); un índice va como número plano.
                        const currency = marketIndexCurrency(index.unit);
                        const value = currency
                            ? fmt.formatPrice(index.price, currency)
                            : `${fmt.formatNumber(index.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${t('screener.indexPoints')}`;
                        const session = typeof index.priceAsOf === 'number' && index.priceAsOf > 0
                            ? fmt.formatMarketDate(index.priceAsOf * 1000, { day: 'numeric', month: 'short' })
                            : null;
                        return (
                            <li key={index.symbol} className="min-w-0 rounded-lg border border-gray-800 bg-gray-900/40 p-3">
                                <p className="truncate text-xs text-gray-400" title={marketIndexName(index, locale)}>
                                    {marketIndexName(index, locale)}
                                </p>
                                <p className="mt-1 truncate font-mono text-base font-semibold text-gray-100">{value}</p>
                                <p className={`mt-0.5 font-mono text-xs ${change === null ? 'text-gray-400' : change >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                    {change === null
                                        ? t('home.market.changeMissing')
                                        : fmt.formatPercent(change, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                </p>
                                <p className="mt-1 truncate text-[11px] text-gray-500">
                                    {session
                                        ? t('home.market.session', { date: session })
                                        : t('home.market.dateMissing')}
                                </p>
                            </li>
                        );
                    })}
                </ul>
            )}
        </section>
    );
}
