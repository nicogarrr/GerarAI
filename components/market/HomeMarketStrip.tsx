import Link from 'next/link';

import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { MarketSnapshotGrid } from '@/components/market/MarketSnapshotGrid';
import { InfoTip } from '@/components/ui/info-tip';
import { getFormat, getT } from '@/lib/i18n/server';

/**
 * Contexto de mercado del inicio, tras «Qué ha cambiado». Misma foto que
 * Explorar y Mercados (`getLiveMarketGroup('indice')`, Yahoo Finance):
 * antes leía la vela diaria del backend y el S&P 500 podía contradecir a
 * Mercados en la misma visita. La hora de la foto y la del proveedor van
 * visibles; el porqué, tras la (i).
 */
export default async function HomeMarketStrip() {
    const [t, fmt, snapshot] = await Promise.all([
        getT(),
        getFormat(),
        getLiveMarketGroup('indice').catch(() => null),
    ]);

    return (
        <section aria-labelledby="home-market-title" className="min-w-0">
            <div className="mb-1 flex items-center justify-between gap-x-3">
                <h2 id="home-market-title" className="flex min-w-0 flex-wrap items-center gap-x-1">
                    <span className="text-xs font-semibold uppercase tracking-[0.12em] text-gray-400">
                        {t('home.market.title')}
                    </span>
                    <InfoTip label={t('home.market.title')}><p>{t('home.market.note')}</p></InfoTip>
                </h2>
                <Link
                    href="/screener"
                    className="inline-flex min-h-11 shrink-0 items-center rounded-md px-2 text-sm font-medium text-teal-300 hover:text-teal-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
                >
                    {t('home.market.openScreener')}
                </Link>
            </div>

            <MarketSnapshotGrid fmt={fmt} snapshot={snapshot} t={t} />
        </section>
    );
}
