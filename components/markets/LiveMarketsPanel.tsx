'use client';

import { useCallback, useEffect, useState } from 'react';
import { InfoTip } from '@/components/ui/info-tip';
import { RefreshCcw } from 'lucide-react';

import { getLiveMarkets } from '@/lib/actions/live-quotes.actions';
import { changeToneClass } from '@/lib/format';
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '@/lib/market/live-quote-instrument-keys.generated';
import {
    formatQuoteAge,
    hasLiveQuotes,
    formatQuoteChange,
    formatQuoteChangePercent,
    localizeInstrumentType,
    quoteAgeSeconds,
    quoteUnitSuffix,
    resolveGroupRows,
    type LiveMarketsResult,
    type LiveQuote,
    type LiveQuoteKind,
    type LiveQuoteSpec,
} from '@/lib/market/live-quotes';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

const POLL_MS = 60_000;

const TABS = [
    { key: 'indice', label: 'markets.live.tabs.indice', note: 'markets.live.notes.indice' },
    { key: 'futuro', label: 'markets.live.tabs.futuro', note: 'markets.live.notes.futuro' },
    { key: 'accion', label: 'markets.live.tabs.accion', note: 'markets.live.notes.accion' },
    { key: 'materia', label: 'markets.live.tabs.materia', note: 'markets.live.notes.materia' },
    { key: 'divisa', label: 'markets.live.tabs.divisa', note: 'markets.live.notes.divisa' },
] as const satisfies readonly { key: LiveQuoteKind; label: Parameters<TranslateFn>[0]; note: Parameters<TranslateFn>[0] }[];

const priceFormatter = (unit: LiveQuote['unit'], decimals: number, locale: Locale) =>
    new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
        // 'USC' (centavos de dolar) va en decimal con sufijo ¢: no es una
        // divisa ISO y pintarlo como $ multiplicaria el precio por 100.
        // 'GBp' (peniques) igual: Intl lo trataria como GBP (£) y pintaria
        // 100x el precio real con sufijo p.
        style: unit === 'index' || unit === 'cruz' || unit === 'USC' || unit === 'GBp' ? 'decimal' : 'currency',
        currency: unit === 'index' || unit === 'cruz' || unit === 'USC' || unit === 'GBp' ? undefined : unit,
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
    });

// Mismo formato de 24 h y día/mes/año en es-ES y en-GB. No crear un
// formateador por instrumento en cada latido del reloj.
const timeFormatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});
const dayFormatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Madrid', day: '2-digit', month: '2-digit', year: 'numeric',
});

function validTime(ms: number): boolean {
    return ms > 0 && Number.isFinite(new Date(ms).getTime());
}

function formatPrice(quote: LiveQuote, locale: Locale): string {
    return priceFormatter(quote.unit, quote.decimals, locale).format(quote.price) + quoteUnitSuffix(quote.unit);
}

function sessionLabel(session: LiveQuote['session'], t: TranslateFn): string | null {
    if (session === 'pre') return t('markets.live.premarket');
    if (session === 'post') return t('markets.live.postmarket');
    return null;
}

function identityLine(quote: LiveQuote, locale: Locale): string {
    const parts = [quote.symbol];
    if (quote.exchangeName) parts.push(quote.exchangeName);
    const kindLabel = localizeInstrumentType(quote.instrumentType, locale);
    if (kindLabel) parts.push(kindLabel);
    return parts.join(' · ');
}

function QuoteRow({ spec, quote, fetchedAt, nowMs }: { spec: LiveQuoteSpec; quote: LiveQuote | null; fetchedAt: number; nowMs: number | null }) {
    const t = useT();
    const locale = useLocale();
    const { na } = useFormat();
    if (!quote) {
        // El proveedor fallo para ESTE instrumento: la fila conserva su
        // identidad (nombre + simbolo) y solo el dato queda N/D.
        return (
            <tr className="border-b border-gray-800/60 transition-colors hover:bg-surface-2/30">
                <td className="py-2.5 pr-2">
                    <div className="text-gray-100">{t(LIVE_QUOTE_INSTRUMENT_KEYS[spec.nameKey])}</div>
                    <div className="text-xs text-gray-500">{spec.symbol}</div>
                </td>
                <td className="py-2.5 px-2 text-right tabular-nums text-gray-500 whitespace-nowrap" colSpan={2}>
                    <span aria-hidden="true">{na}</span>
                    <span className="sr-only">{t('markets.live.noQuote')}</span>
                </td>
            </tr>
        );
    }
    const changeClass = changeToneClass(quote.changePercent);
    // Edad contra el reloj actual (no contra el momento de la descarga): si
    // los refrescos fallan y se conserva el último dato bueno, el rótulo sigue
    // creciendo en vez de quedar congelado. nowMs es null hasta montar para no
    // romper la hidratación (el HTML del servidor usa fetchedAt).
    const reference = Math.max(fetchedAt, nowMs ?? 0);
    // Una hora posterior a la descarga no demuestra frescura. No sustituir
    // un timestamp ausente o inválido por la hora del panel o del navegador.
    const ms = (quote.timestamp ?? 0) * 1000;
    const timed = validTime(ms) && ms <= (fetchedAt || reference);
    const age = timed ? quoteAgeSeconds(reference, quote.timestamp) : null;
    const day = timed ? dayFormatter.format(ms) : null;
    const session = sessionLabel(quote.session, t);
    return (
        <tr className="border-b border-gray-800/60 transition-colors hover:bg-surface-2/30">
            <td className="py-2.5 pr-2">
                <div className="text-gray-100">{t(LIVE_QUOTE_INSTRUMENT_KEYS[quote.nameKey])}</div>
                <div className="text-xs text-gray-500">{identityLine(quote, locale)}</div>
                <div className="text-xs tabular-nums text-gray-500">
                    {day && day !== dayFormatter.format(reference) ? (
                        <span className="block text-amber-300">{t('markets.live.earlierDate', { date: day })}</span>
                    ) : null}
                    {timed ? <time dateTime={new Date(ms).toISOString()}>{timeFormatter.format(ms)}</time> : t('markets.live.noTime')}
                    {/* La frase de edad es una unidad inseparable: si la linea
                        no cabe (390 + autosizing), salta entera a la 2ª linea
                        en vez de dejar "min" huerfano. No se recorta dato. */}
                    {age !== null ? (
                        <>
                            {' · '}
                            <span className="whitespace-nowrap">{formatQuoteAge(age, locale)}</span>
                        </>
                    ) : ''}
                    {session ? ` · ${session}` : ''}
                </div>
            </td>
            <td className="py-2.5 px-2 text-right font-medium tabular-nums text-gray-100 whitespace-nowrap">{formatPrice(quote, locale)}</td>
            <td className={`py-2.5 pl-2 text-right tabular-nums whitespace-nowrap ${changeClass}`}>
                {quote.change === null || quote.changePercent === null ? (
                    na
                ) : (
                    <>
                        <div>{formatQuoteChange(quote.change, quote.decimals, locale)}</div>
                        <div className="text-xs">({formatQuoteChangePercent(quote.changePercent, locale)}%)</div>
                    </>
                )}
            </td>
        </tr>
    );
}

export function LiveMarketsPanel({ initial }: { initial: LiveMarketsResult | null }) {
    const t = useT();
    const [data, setData] = useState<LiveMarketsResult | null>(() => hasLiveQuotes(initial) ? initial : null);
    const [refreshing, setRefreshing] = useState(false);
    const [failed, setFailed] = useState(() => !hasLiveQuotes(initial));
    // Reloj del rótulo de antigüedad: null hasta montar (hidratación); luego
    // late cada 30 s para que «hace N min» envejezca aunque fallen los refrescos.
    const [nowMs, setNowMs] = useState<number | null>(null);
    useEffect(() => {
        const tickClock = () => setNowMs(Date.now());
        tickClock();
        const timer = setInterval(tickClock, 30_000);
        return () => clearInterval(timer);
    }, []);

    const refresh = useCallback(async () => {
        setRefreshing(true);
        try {
            const next = await getLiveMarkets();
            // Also guard old cached/all-null responses during a rolling update.
            if (!hasLiveQuotes(next)) throw new Error('live_quotes_unavailable');
            setData(next);
            setFailed(false);
            setNowMs(Date.now());
        } catch {
            // Conservamos lo ultimo bueno; la antigüedad por fila sigue siendo honesta.
            setFailed(true);
        } finally {
            setRefreshing(false);
        }
    }, []);

    useEffect(() => {
        // Pestaña oculta: no gastar red ni batería sondeando cotizaciones que
        // nadie ve; al volver a la pestaña se refresca al instante. Mismo
        // patrón que CompanyHeaderQuote.
        const tick = () => {
            if (document.visibilityState === 'visible') void refresh();
        };
        const timer = setInterval(tick, POLL_MS);
        document.addEventListener('visibilitychange', tick);
        return () => {
            clearInterval(timer);
            document.removeEventListener('visibilitychange', tick);
        };
    }, [refresh]);

    const fetchedAt = data && validTime(data.fetchedAt) ? data.fetchedAt : 0;
    const fetchedDay = fetchedAt ? dayFormatter.format(fetchedAt) : null;
    const earlier = fetchedDay && nowMs && fetchedDay !== dayFormatter.format(nowMs);
    return (
        <div className="mt-4">
            <div className="flex items-center justify-between gap-2 text-xs text-gray-500">
                <span role="status" aria-live="polite">
                    {!data ? t('markets.live.providerUnavailable') : fetchedAt
                        ? t('markets.live.updatedAt', { time: timeFormatter.format(fetchedAt) })
                        : t('markets.live.noTime')}
                    {earlier ? ` · ${fetchedDay}` : ''}
                    {failed && data ? t('markets.live.lastFailed') : ''}
                </span>
                <Button className="min-w-11" variant="ghost" size="sm" onClick={refresh} disabled={refreshing} aria-label={t('markets.live.refresh')}>
                    <RefreshCcw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />
                </Button>
            </div>
            <Tabs defaultValue="indice" className="mt-3">
                <TabsList aria-label={t('markets.metaTitle')}>
                    {TABS.map((tab) => (
                        <TabsTrigger className="min-h-11" key={tab.key} value={tab.key}>{t(tab.label)}</TabsTrigger>
                    ))}
                </TabsList>
                {TABS.map((tab) => {
                    const group = data?.groups.find((g) => g.key === tab.key);
                    const rows = group ? resolveGroupRows(tab.key, group.quotes) : [];
                    return (
                        <TabsContent key={tab.key} value={tab.key}>
                            <span className="mb-1 inline-flex"><InfoTip label={t(tab.label)}><p>{t(tab.note)}</p></InfoTip></span>
                            {data && !rows.some(({ quote }) => quote !== null) ? (
                                <p role="status" className="py-2 text-sm text-gray-400">{t('markets.live.groupEmpty')}</p>
                            ) : null}
                            {group ? (
                                <table className="w-full text-sm">
                                    {/* Caption y cabeceras solo para lectores de pantalla: la tabla
                                        no tenía nombre ni cabeceras de columna, y un lector leía
                                        números sueltos sin saber qué eran. sr-only: el diseño visual
                                        no cambia. */}
                                    <caption className="sr-only">{t('markets.live.tableCaption', { group: t(tab.label) })}</caption>
                                    <thead className="sr-only">
                                        <tr>
                                            <th scope="col">{t('markets.live.columns.instrument')}</th>
                                            <th scope="col">{t('markets.live.columns.price')}</th>
                                            <th scope="col">{t('markets.live.columns.change')}</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {rows.map(({ spec, quote }) => (
                                            <QuoteRow key={spec.symbol} spec={spec} quote={quote} fetchedAt={fetchedAt} nowMs={nowMs} />
                                        ))}
                                    </tbody>
                                </table>
                            ) : null}
                        </TabsContent>
                    );
                })}
            </Tabs>
            <p className="mt-4 text-xs leading-5 text-gray-500">
                {t('markets.live.footer')}
            </p>
        </div>
    );
}
