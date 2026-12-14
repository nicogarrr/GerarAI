import Link from 'next/link';

import { changeToneClass } from '@/lib/format';
import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import { LIVE_INDICES, type LiveMarketsResult } from '@/lib/market/live-quotes';
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '@/lib/market/live-quote-instrument-keys.generated';

/**
 * Foto de mercado compartida por Inicio y Explorar: la MISMA lectura que
 * Mercados (`getLiveMarketGroup('indice')`, Yahoo Finance, misma caché),
 * no la vela diaria del backend que pintaban antes estas dos pantallas.
 * Por eso el S&P 500 ya no puede decir -1,2 % aquí y -0,30 % en Mercados:
 * es el mismo snapshot, con su hora de foto y la hora del proveedor por
 * índice. Solo se enseñan cinco índices de referencia; el panel completo
 * vive en /mercados.
 */
const SNAPSHOT_SYMBOLS = ['^GSPC', '^IXIC', '^DJI', '^IBEX', '^STOXX50E'] as const;

const timeFormatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const dayFormatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Madrid', day: '2-digit', month: '2-digit', year: 'numeric',
});

export function MarketSnapshotGrid({
    snapshot,
    t,
    fmt,
    unavailableLabel,
}: {
    snapshot: LiveMarketsResult | null;
    t: TranslateFn;
    fmt: Formatters;
    /** Copy de la pantalla que la usa; por defecto, el de Inicio. */
    unavailableLabel?: string;
}) {
    const quotes = snapshot?.groups.find((group) => group.key === 'indice')?.quotes ?? [];
    const bySymbol = new Map(quotes.filter(Boolean).map((quote) => [quote!.symbol, quote!]));
    const rows = SNAPSHOT_SYMBOLS.map((symbol) => ({
        spec: LIVE_INDICES.find((item) => item.symbol === symbol),
        quote: bySymbol.get(symbol) ?? null,
    })).filter((row) => row.spec);

    if (!snapshot || rows.every((row) => row.quote === null)) {
        return (
            <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-4 text-sm text-gray-400">
                {unavailableLabel ?? t('home.market.unavailable')}
            </p>
        );
    }

    const fetchedAt = snapshot.fetchedAt;
    return (
        <div className="min-w-0">
            <p className="mb-1.5 flex flex-wrap items-baseline gap-x-2 text-sm text-gray-400">
                <span>{t('home.market.snapshot', { time: timeFormatter.format(fetchedAt) })}</span>
                <Link
                    href="/mercados"
                    className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200"
                >
                    {t('discover.market.open')}
                </Link>
            </p>
            <ul className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-gray-700/60 bg-gray-700/40 sm:grid-cols-3 xl:grid-cols-5">
                {rows.map(({ spec, quote }) => {
                    const name = t(LIVE_QUOTE_INSTRUMENT_KEYS[spec!.nameKey]);
                    const quoteMs = quote?.timestamp ? quote.timestamp * 1000 : null;
                    const quoteTime = quoteMs !== null && Number.isFinite(quoteMs) && quoteMs <= fetchedAt
                        ? `${dayFormatter.format(quoteMs) !== dayFormatter.format(fetchedAt) ? `${dayFormatter.format(quoteMs)} ` : ''}${timeFormatter.format(quoteMs)}`
                        : null;
                    const session = quote?.session === 'pre'
                        ? t('markets.live.premarket')
                        : quote?.session === 'post'
                            ? t('markets.live.postmarket')
                            : null;
                    return (
                        <li key={spec!.symbol} className="min-w-0 bg-surface-1 px-3 py-2.5">
                            <p className="flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-xs font-medium text-gray-400">
                                <span className="truncate" title={name}>{name}</span>
                                {quoteTime ? (
                                    <span className="shrink-0 tabular-nums text-gray-500" data-testid="market-row-freshness">
                                        <time dateTime={new Date(quoteMs!).toISOString()}>{quoteTime}</time>
                                        {session ? ` · ${session}` : ''}
                                    </span>
                                ) : null}
                            </p>
                            {quote ? (
                                <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
                                    <span className="truncate text-[15px] font-semibold tracking-tight text-gray-100 tabular-nums">
                                        {fmt.formatNumber(quote.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} {t('screener.indexPoints')}
                                    </span>
                                    <span className={`text-xs font-medium tabular-nums ${changeToneClass(quote.changePercent)}`}>
                                        {quote.changePercent === null
                                            ? t('home.market.changeMissing')
                                            : fmt.formatPercent(quote.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                    </span>
                                </p>
                            ) : (
                                <p className="mt-0.5 text-[15px] font-semibold text-gray-500 tabular-nums">{fmt.na}</p>
                            )}
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}
