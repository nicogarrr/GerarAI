import Link from 'next/link';
import type { CriptoMarketItem, CriptoMarketResult } from '@/lib/actions/cripto.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { changeToneClass } from '@/lib/format';
import { coverageCounts } from '@/lib/market/mercado-lectura';
import { InfoTip } from '@/components/ui/info-tip';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

type Fmt = {
    price: (usd: number) => string;
    volume: (usd: number) => string;
    dateTime: (iso: string) => string;
    percent: (pct: number) => string;
};

function hasMarketData(item: CriptoMarketItem): boolean {
    return item.estado === 'ok' && item.precio_usd !== null && item.volumen_usd_24h !== null;
}

function MarketRow({ item, ti, fmt }: { item: CriptoMarketItem; ti: TiFn; fmt: Fmt }) {
    const hasData = hasMarketData(item);
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">
                    {item.rank !== null ? `${item.rank}. ` : ''}{item.nombre} ({item.simbolo})
                </span>
                {hasData ? (
                    <span className="text-lg font-semibold tabular-nums text-gray-100" title={ti('markets.cripto.marketPrice')}>
                        {fmt.price(item.precio_usd as number)}
                        {item.variacion_pct !== null && item.variacion_pct !== undefined ? (
                            <span
                                className={`ml-2 text-sm font-medium ${changeToneClass(item.variacion_pct)}`}
                                title={ti('markets.cripto.marketChangeHint')}
                            >
                                {fmt.percent(item.variacion_pct)}
                            </span>
                        ) : null}
                    </span>
                ) : (
                    <span className="text-sm text-gray-400">{ti('markets.cripto.marketNoFigure')}</span>
                )}
            </div>
            {hasData ? (
                <dl className="grid grid-cols-1 gap-1 text-sm text-gray-200 sm:grid-cols-2">
                    <div>
                        <dt className="text-xs text-gray-400" title={ti('markets.cripto.marketVolumeHint')}>
                            {ti('markets.cripto.marketVolume')}
                        </dt>
                        <dd>{fmt.volume(item.volumen_usd_24h as number)}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-400">{ti('markets.cripto.marketContrast')}</dt>
                        <dd>
                            {item.precio_contraste_usd !== null
                                ? fmt.price(item.precio_contraste_usd)
                                : ti('markets.cripto.marketNoContrast')}
                        </dd>
                    </div>
                </dl>
            ) : null}
            {item.aviso && hasData ? (
                <p role="status" className="text-xs text-gray-400">{ti('markets.cripto.marketDivergence')}</p>
            ) : null}
        </li>
    );
}

export function MarketSection({ data, ti = esT, fmt, retryAllowed = true }: {
    data: CriptoMarketResult | null; ti?: TiFn; fmt: Fmt; retryAllowed?: boolean;
}) {
    const stale = data !== null && data.status === 'partial' && data.items.length === 0 && data.leido !== null;
    const visibleItems = data?.items.filter(hasMarketData) ?? [];
    const missingContrast = visibleItems.filter((item) => item.precio_contraste_usd === null).length;
    const contrastNote = missingContrast === 0 ? null
        : missingContrast < visibleItems.length ? 'markets.cripto.marketPartialContrastNote'
        : 'markets.cripto.marketNoContrastNote';
    return (
        <section aria-labelledby="cripto-mercado-title">
            <div className="flex items-center gap-1">
                <h2 id="cripto-mercado-title" className="text-xl font-semibold text-gray-100">
                    {ti('markets.cripto.marketTitle')}
                </h2>
                <InfoTip label={ti('markets.cripto.marketTitle')}><p>{ti('markets.cripto.marketNote')}</p></InfoTip>
            </div>
            {data !== null && data.items.length > 0 ? (
                <p className="mt-1 text-sm tabular-nums text-gray-300">
                    {(() => {
                        // Mismo criterio que la fila (MarketRow.hasData):
                        // sin volumen la fila dice «sin cifra», así que el
                        // conteo no puede contarla como «con datos».
                        const counts = coverageCounts(data.items, hasMarketData);
                        return ti('markets.cripto.marketCounts', {
                            withData: counts.withData,
                            total: counts.total,
                            without: counts.withoutData > 0
                                ? ti('markets.cripto.marketCountsWithout', { count: counts.withoutData })
                                : '',
                        });
                    })()}
                </p>
            ) : null}
            {data === null || data.items.length === 0 ? (
                <div role="status" className="mt-4 text-sm text-gray-400">
                    <p>
                        {data === null
                            ? ti('markets.cripto.marketLoadError')
                            : data.status === 'restricted'
                            ? ti('markets.cripto.marketRestricted')
                            : stale
                            ? ti('markets.cripto.marketStale', { date: fmt.dateTime(data.leido as string) })
                            : ti('markets.cripto.marketUnavailable')}
                    </p>
                    {retryAllowed && (data === null || data.status !== 'restricted') ? (
                        <Link href="/cripto" className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('common.actions.retry')}
                        </Link>
                    ) : null}
                </div>
            ) : (
                <>
                    <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                        {data.items.map((item) => (
                            <MarketRow key={item.simbolo} item={item} ti={ti} fmt={fmt} />
                        ))}
                    </ul>
                    {data.leido ? (
                        <p className="mt-2 text-xs text-gray-400">
                            {ti('markets.cripto.marketRead', { date: fmt.dateTime(data.leido) })}
                        </p>
                    ) : null}
                    {data.actualizando && data.leido ? (
                        <p role="status" className="mt-1 text-xs text-gray-400">
                            {ti('markets.cripto.marketRefreshing', { date: fmt.dateTime(data.leido) })}
                        </p>
                    ) : data.fuente_caida && data.leido ? (
                        <p role="status" className="mt-1 text-xs text-gray-400">
                            {ti('markets.cripto.marketSourceDown', { date: fmt.dateTime(data.leido) })}
                        </p>
                    ) : null}
                    {contrastNote && !data.fuente_caida && !data.actualizando ? (
                        <p role="status" className="mt-1 text-xs text-gray-400">{ti(contrastNote)}</p>
                    ) : null}
                    <p className="mt-2 text-sm text-gray-200">
                        <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={data.fuente_url} target="_blank" rel="noopener noreferrer">{ti('markets.cripto.marketSource')}</a>
                        {' · '}
                        <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={data.contraste_url} target="_blank" rel="noopener noreferrer">{ti('markets.cripto.marketContrastSource')}</a>
                        {' · '}{ti('markets.cripto.marketDisclaimer')}
                    </p>
                </>
            )}
        </section>
    );
}
