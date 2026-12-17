import Link from 'next/link';
import type { ReactNode } from 'react';

import { ABSENCE_TOKEN } from '@/lib/absence';
import { changeToneClass } from '@/lib/format';
import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import { LIVE_INDICES, type LiveMarketsResult, type LiveQuote } from '@/lib/market/live-quotes';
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
    unavailableAction,
    showMarketLink = true,
}: {
    snapshot: LiveMarketsResult | null;
    t: TranslateFn;
    fmt: Formatters;
    /** Copy de la pantalla que la usa; por defecto, el de Inicio. */
    unavailableLabel?: string;
    unavailableAction?: ReactNode;
    /** Explorar ya tiene el destino visible en su cabecera durante la carga. */
    showMarketLink?: boolean;
}) {
    const quotes = snapshot?.groups.find((group) => group.key === 'indice')?.quotes ?? [];
    const bySymbol = new Map<string, LiveQuote>();
    for (const quote of quotes) {
        // La unidad aquí siempre es puntos. Una foto parcial o desactualizada
        // no debe convertir otro instrumento en índice ni inventar un cero.
        if (quote?.kind === 'indice' && quote.unit === 'index' && Number.isFinite(quote.price) && quote.price > 0) {
            bySymbol.set(quote.symbol, quote);
        }
    }
    const fetchedAt = snapshot?.fetchedAt ?? 0;
    const validCut = Number.isFinite(fetchedAt) && fetchedAt > 0 && Number.isFinite(new Date(fetchedAt).getTime());
    const rows = SNAPSHOT_SYMBOLS.map((symbol) => {
        const quote = bySymbol.get(symbol) ?? null;
        const ms = quote?.timestamp ? quote.timestamp * 1000 : 0;
        return {
            spec: LIVE_INDICES.find((item) => item.symbol === symbol),
            quote,
            quoteMs: validCut && ms > 0 && ms <= fetchedAt ? ms : null,
        };
    }).filter((row) => row.spec);

    const unavailable = (
        <>
            <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-4 text-sm text-gray-400">
                {unavailableLabel ?? (snapshot && quotes.length === 0 ? t('home.market.empty') : t('home.market.unavailable'))}
            </p>
            {unavailableAction}
        </>
    );
    if (!snapshot || rows.every((row) => row.quote === null)) return unavailable;

    // Un grupo puede tener otros índices válidos, pero ninguna referencia
    // visible con fecha verificable. No disfrazarlo de cinco datos vacíos.
    const hasDatedRows = rows.some(row => row.quoteMs !== null);
    const source = validCut
        ? t('home.market.sourceCut', { date: dayFormatter.format(fetchedAt), time: timeFormatter.format(fetchedAt) })
        : t('home.market.source');
    return (
        <div className="min-w-0">
            <p className="mb-1.5 flex flex-wrap items-baseline gap-x-2 text-sm text-gray-400">
                <span>{source}</span>
                {showMarketLink && (
                    <Link
                        href="/mercados"
                        className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    >
                        {t('discover.market.open')}
                    </Link>
                )}
            </p>
            {!hasDatedRows ? unavailable : <ul className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-gray-700/60 bg-gray-700/40 sm:grid-cols-3 xl:grid-cols-5">
                {rows.map(({ spec, quote, quoteMs }) => {
                    const name = t(LIVE_QUOTE_INSTRUMENT_KEYS[spec!.nameKey]);
                    const changePercent = quote?.changePercent != null && Number.isFinite(quote.changePercent) && quote.changePercent >= -100 ? quote.changePercent : null;
                    const quoteTime = quoteMs !== null
                        ? `${dayFormatter.format(quoteMs) !== dayFormatter.format(fetchedAt) ? `${dayFormatter.format(quoteMs)} ` : ''}${timeFormatter.format(quoteMs)}`
                        : null;
                    const dated = quoteTime !== null;
                    const session = quote?.session === 'pre'
                        ? t('markets.live.premarket')
                        : quote?.session === 'post'
                            ? t('markets.live.postmarket')
                            : null;
                    return (
                        <li key={spec!.symbol} className="min-w-0 bg-surface-1 px-3 py-2.5 last:col-span-2 xl:last:col-span-1">
                            <p className="wrap-anywhere text-xs font-medium text-gray-400">{name}</p>
                            {quote && dated ? (
                                <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
                                    <span className="min-w-0 wrap-anywhere text-[15px] font-semibold tracking-tight text-gray-100 tabular-nums">
                                        {fmt.formatNumber(quote.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} {t('screener.indexPoints')}
                                    </span>
                                    <span className={`text-xs font-medium tabular-nums ${changeToneClass(changePercent, /VIX/i.test(spec!.symbol))}`}>
                                        {changePercent === null
                                            ? t('home.market.changeMissing')
                                            : fmt.formatPercent(changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                    </span>
                                    {changePercent !== null && quote.changeReferenceDate ? (
                                        <span className="text-xs tabular-nums text-gray-500">{t('markets.live.changeBase', { date: dayFormatter.format(new Date(`${quote.changeReferenceDate}T12:00:00Z`)) })}</span>
                                    ) : null}
                                </p>
                            ) : (
                                <p className="mt-0.5 text-[15px] font-semibold text-gray-500 tabular-nums"><span aria-hidden="true">{ABSENCE_TOKEN}</span><span className="sr-only">{fmt.na}</span></p>
                            )}
                            {quoteTime ? (
                                <p className="mt-0.5 wrap-anywhere text-xs tabular-nums text-gray-500" data-testid="market-row-freshness">
                                    <time dateTime={new Date(quoteMs!).toISOString()}>{quoteTime}</time>
                                    {session ? ` ${session}` : ''}
                                </p>
                            ) : null}
                        </li>
                    );
                })}
            </ul>}
        </div>
    );
}
