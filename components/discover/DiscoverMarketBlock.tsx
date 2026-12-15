import { Suspense, use } from 'react';
import Link from 'next/link';

import { MarketSnapshotGrid } from '@/components/market/MarketSnapshotGrid';
import { InfoTip } from '@/components/ui/info-tip';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { getMarketMoversResult, type MarketMover } from '@/lib/actions/market.actions';
import { changeToneClass } from '@/lib/format';
import { DiscoverPending } from './DiscoverPending';
import { getFormat, getT } from '@/lib/i18n/server';

function MoverList({
    rows,
    empty,
    fmt,
}: {
    rows: MarketMover[];
    empty: string;
    fmt: Awaited<ReturnType<typeof getFormat>>;
}) {
    if (rows.length === 0) {
        return <p className="mt-2 text-sm text-gray-500">{empty}</p>;
    }
    return (
        <ul className="mt-2 divide-y divide-gray-700/40">
            {rows.map((row) => (
                <li key={row.ticker} className="flex items-center justify-between gap-3 py-2">
                    <div className="min-w-0">
                        <Link className="relative text-base font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']" href={`/research/${encodeURIComponent(row.ticker)}`}>
                            {row.ticker}
                        </Link>
                        {row.name && row.name.trim().toUpperCase() !== row.ticker.trim().toUpperCase() ? (
                            <p className="truncate text-sm text-gray-400" title={row.name}>{row.name}</p>
                        ) : null}
                    </div>
                    <span className={`shrink-0 font-mono text-lg font-bold tabular-nums ${changeToneClass(row.change_pct)}`}>
                        {row.change_pct === null
                            ? fmt.na
                            : fmt.formatPercent(row.change_pct, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                    </span>
                </li>
            ))}
        </ul>
    );
}

type MarketLabels = {
    t: Awaited<ReturnType<typeof getT>>;
    fmt: Awaited<ReturnType<typeof getFormat>>;
};

function MarketRetry({ t }: Pick<MarketLabels, 't'>) {
    return (
        <p className="mt-3 text-sm">
            <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href="/discover">{t('discover.market.retry')}</a>
        </p>
    );
}

function Indices({ t, fmt, reading }: MarketLabels & { reading: Promise<Awaited<ReturnType<typeof getLiveMarketGroup>> | null> }) {
    // Misma foto que Inicio y Mercados (Yahoo Finance, misma caché): antes
    // Explorar leía la vela diaria del backend y podía contradecir a
    // Mercados en la misma visita.
    const snapshot = use(reading);
    return (
        <>
            <MarketSnapshotGrid
                fmt={fmt}
                snapshot={snapshot}
                t={t}
                unavailableLabel={t('discover.market.indicesUnavailable')}
            />
            {snapshot === null ? <MarketRetry t={t} /> : null}
        </>
    );
}

function Movers({ t, fmt, reading }: MarketLabels & { reading: ReturnType<typeof getMarketMoversResult> }) {
    const moversResult = use(reading);
    const movers = moversResult.data;
    const sessionDate = movers?.session_date ?? movers?.as_of ?? null;
    // «Hoy» solo si la sesión es hoy en Madrid; una sesión del 11-dic junto a
    // índices del 14-dic no puede leerse como movimiento de hoy (auditoría).
    const madridToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
    const staleSession = Boolean(sessionDate && sessionDate.slice(0, 10) < madridToday);
    return (
        <>
            {!moversResult.error && sessionDate ? (
                <p className={`mt-4 text-sm font-medium ${staleSession ? 'text-amber-300' : 'text-gray-300'}`} role={staleSession ? 'status' : undefined}>
                    {t('discover.market.moversAsOf', { date: fmt.formatMarketDate(sessionDate) })}
                    {staleSession ? ` ${t('discover.market.moversStale')}` : ''}
                </p>
            ) : !moversResult.error && (movers?.gainers.length || movers?.losers.length) ? (
                // Sin sesión declarada no se pinta la lista como si fuera de
                // hoy junto a índices fechados: se declara que no consta.
                <p className="mt-4 text-sm font-medium text-amber-300" role="status">{t('discover.market.moversNoDate')}</p>
            ) : null}
            <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                <div className="min-w-0 rounded-xl border border-gray-700/50 bg-surface-2/40 p-3.5">
                    <h3 className="text-base font-semibold text-gray-200">{t('discover.market.gainers')}</h3>
                    {moversResult.error ? (
                        <p className="mt-2 text-sm text-gray-500">{t('discover.market.moversUnavailable')}</p>
                    ) : (
                        <MoverList empty={t('discover.market.moversEmpty')} fmt={fmt} rows={movers?.gainers ?? []} />
                    )}
                </div>
                <div className="min-w-0 rounded-xl border border-gray-700/50 bg-surface-2/40 p-3.5">
                    <h3 className="text-base font-semibold text-gray-200">{t('discover.market.losers')}</h3>
                    {moversResult.error ? (
                        <p className="mt-2 text-sm text-gray-500">{t('discover.market.moversUnavailable')}</p>
                    ) : (
                        <MoverList empty={t('discover.market.moversEmpty')} fmt={fmt} rows={movers?.losers ?? []} />
                    )}
                </div>
            </div>
            {moversResult.error ? <MarketRetry t={t} /> : null}
        </>
    );
}

// Las dos lecturas arrancan una sola vez. Ni los enlaces ni los primeros datos
// listos dependen del plazo de la otra fuente.
export default async function DiscoverMarketBlock() {
    const indices = getLiveMarketGroup('indice').catch(() => null);
    const movers = getMarketMoversResult(5);
    const [t, fmt] = await Promise.all([getT(), getFormat()]);
    return (
        <section aria-labelledby="discover-market-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="discover-market-title" className="flex items-center gap-1 text-xl font-semibold tracking-tight text-gray-100">{t('discover.market.title')}<InfoTip label={t('discover.market.title')}><p>{t('home.market.note')}</p></InfoTip></h2>
                    <p className="mt-1 text-sm text-gray-400">{t('discover.market.subtitle')}</p>
                </div>
                <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/screener">
                    {t('discover.market.open')}
                </Link>
            </div>

            <Suspense fallback={<DiscoverPending inline t={t} title={t('markets.live.tabs.indice')} />}>
                <Indices t={t} fmt={fmt} reading={indices} />
            </Suspense>
            <Suspense fallback={<DiscoverPending inline t={t} title={`${t('discover.market.gainers')} · ${t('discover.market.losers')}`} />}>
                <Movers t={t} fmt={fmt} reading={movers} />
            </Suspense>
        </section>
    );
}
