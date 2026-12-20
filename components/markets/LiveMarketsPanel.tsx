'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { InfoTip } from '@/components/ui/info-tip';
import { PlainSummary } from '@/components/ui/experience-mode';
import { RefreshCcw } from 'lucide-react';

import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { changeToneClass, formatFxPair, formatFxRate, formatNumber, visibleIntlSpaces } from '@/lib/format';
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '@/lib/market/live-quote-instrument-keys.generated';
import {
    formatQuoteAge,
    hasLiveQuotes,
    formatQuoteChange,
    formatQuoteChangePercent,
    isLiveGroupFresh,
    localizeInstrumentType,
    mergeLiveGroupsCache,
    quoteAgeSeconds,
    quoteUnitSuffix,
    resolveGroupRows,
    seedLiveGroupsCache,
    type LiveGroupsCache,
    type LiveMarketsResult,
    type LiveQuote,
    type LiveQuoteKind,
    type LiveQuoteSpec,
} from '@/lib/market/live-quotes';
import { liveRowDelayState, publishedDelayMinutes } from '@/lib/market/live-quote-delay';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import { Button } from '@/components/ui/button';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

const POLL_MS = 30_000;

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
        // Miles siempre agrupados en es-ES (6.500,00), como formatNumber:
        // el defecto de Intl no agrupa 4 cifras y la lista mezclaba
        // «6500» con «25.000» en la misma columna.
        useGrouping: 'always',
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
    // Espacio normal importe-divisa: el NBSP de Intl se leía «44,85GBP».
    const amount = visibleIntlSpaces(priceFormatter(quote.unit, quote.decimals, locale).format(quote.price)) + quoteUnitSuffix(quote.unit);
    // Un cruce sin unidad es una cifra pelada: EUR/USD lleva la divisa
    // cotizada («1,0733 USD» = USD por 1 EUR, ver formatFxRate).
    if (quote.unit !== 'cruz') return amount;
    const quoteCurrency = formatFxPair(quote.symbol).split('/')[1];
    return quoteCurrency ? `${amount} ${quoteCurrency}` : amount;
}

function sessionLabel(session: LiveQuote['session'], t: TranslateFn): string | null {
    if (session === 'pre') return t('markets.live.premarket');
    if (session === 'post') return t('markets.live.postmarket');
    return null;
}

function identityLine(quote: LiveQuote, locale: Locale, t: TranslateFn): string {
    // El símbolo crudo del proveedor («EURUSD=X») no es copy: un cruce se
    // lee «EUR/USD». El resto de símbolos se conserva tal cual.
    const parts = [formatFxPair(quote.symbol)];
    // EUR/USD es la referencia BCE, no Yahoo: su fuente se declara en la
    // propia fila, igual que en el indicador de Mercados.
    if (quote.source === 'ecb-reference') parts.push(t('markets.horizon.sourceCopy.frankfurterEcb.name'));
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
                    <div className="text-sm text-gray-500">{formatFxPair(spec.symbol)}</div>
                </td>
                <td className="py-2.5 px-2 text-right tabular-nums text-gray-500 whitespace-nowrap" colSpan={2}>
                    {/* N/D con motivo visible, no solo para lector de
                        pantalla: sin cotización del proveedor. */}
                    <span>{na}</span>
                    <span className="block text-sm">{t('markets.live.noQuote')}</span>
                </td>
            </tr>
        );
    }
    // Edad contra el reloj actual (no contra el momento de la descarga): si
    // los refrescos fallan y se conserva el último dato bueno, el rótulo sigue
    // creciendo en vez de quedar congelado. nowMs es null hasta montar para no
    // romper la hidratación (el HTML del servidor usa fetchedAt).
    const reference = Math.max(fetchedAt, nowMs ?? 0);
    // Una hora posterior a la descarga no demuestra frescura. No sustituir
    // un timestamp ausente o inválido por la hora del panel o del navegador.
    const ms = (quote.timestamp ?? 0) * 1000;
    const timed = validTime(ms) && ms <= (fetchedAt || reference);
    // Referencia diaria BCE (EUR/USD): se pinta con su fecha y fuente,
    // sin hora ni antigüedad intradía y sin cambio (no hay cierre
    // previo en esta lectura). No depende del timestamp de Yahoo.
    const ecbReference = quote.source === 'ecb-reference' && quote.referenceDate ? quote.referenceDate : null;
    const { change, changePercent } = quote;
    const showChange = !ecbReference && timed && change !== null && changePercent !== null;
    // VIX: subir es más volatilidad (riesgo), no positivo: tono invertido.
    const changeClass = changeToneClass(showChange ? changePercent : null, quote.symbol === '^VIX');
    const age = timed ? quoteAgeSeconds(reference, quote.timestamp) : null;
    const day = timed ? dayFormatter.format(ms) : null;
    // Frescura por plaza: la clase PUBLICADA por el proveedor (acciones) se
    // compara con la edad observada; la etiqueta visible solo habla de edad,
    // nunca infiere cierre ni sesión (día civil de Madrid, no calendario de
    // la plaza), y la clase esperada va en el detalle accesible.
    const delayState = liveRowDelayState(spec, {
        hasQuote: true,
        timed,
        ageSeconds: age,
        sameDay: timed && day === dayFormatter.format(reference),
    });
    const publishedDelay = publishedDelayMinutes(spec);
    // Only the timestamped pre/post print identifies a session.
    // regularMarketTime does not attest a regular-session close.
    const session = timed ? sessionLabel(quote.session, t) : null;
    return (
        <tr className="border-b border-gray-800/60 transition-colors hover:bg-surface-2/30">
            <td className="py-2.5 pr-2">
                <div className="text-gray-100">{t(LIVE_QUOTE_INSTRUMENT_KEYS[quote.nameKey])}</div>
                <div className="text-sm text-gray-500">{identityLine(quote, locale, t)}</div>
                <div className="text-sm tabular-nums text-gray-500">
                    {!ecbReference && day && day !== dayFormatter.format(reference) ? (
                        <span className="block text-gray-400">{t('markets.live.earlierDate', { date: day })}</span>
                    ) : null}
                    {/* Fecha siempre junto a la hora del proveedor: una hora
                        suelta no dice de qué sesión es el dato. */}
                    {!ecbReference && delayState === 'older-than-published' && publishedDelay !== null ? (
                        <span className="block text-gray-400">
                            {t('markets.live.olderThanPublished')}
                            {/* Detalle accesible de la clase esperada: la etiqueta visible
                                solo habla de edad; la clase publicada va en texto oculto. */}
                            <span className="sr-only">
                                {publishedDelay === 0
                                    ? ` ${t('markets.live.expectedImmediate')}`
                                    : ` ${t('markets.live.expectedMinutes', { minutes: publishedDelay })}`}
                            </span>
                        </span>
                    ) : null}
                    {!ecbReference && delayState === 'class-unknown' && spec.kind === 'accion' ? (
                        <span className="block">{t('markets.live.delayUnpublished')}</span>
                    ) : null}
                    {ecbReference ? (
                        <time dateTime={ecbReference}>{dayFormatter.format(new Date(`${ecbReference}T12:00:00Z`))}</time>
                    ) : timed ? <time dateTime={new Date(ms).toISOString()}>{day} · {timeFormatter.format(ms)}</time> : t('markets.live.noTime')}
                    {/* La frase de edad es una unidad inseparable: si la linea
                        no cabe (390 + autosizing), salta entera a la 2ª linea
                        en vez de dejar "min" huerfano. No se recorta dato. */}
                    {!ecbReference && age !== null ? (
                        <>
                            {' · '}
                            <span className="whitespace-nowrap">{formatQuoteAge(age, locale)}</span>
                        </>
                    ) : ''}
                    {!ecbReference && session ? ` · ${session}` : ''}
                </div>
            </td>
            {/* Sin timestamp del proveedor no hay as-of: un EUR/USD sin
                fecha (1,0754 de otra temporada) no se pinta como precio
                actual junto a la conversión fechada de Cartera. */}
            <td className="py-2.5 px-2 text-right font-medium tabular-nums text-gray-100 whitespace-nowrap" title={(timed || ecbReference) && quote.unit === 'cruz' ? formatFxRate(quote.price, quote.symbol, { digits: quote.decimals }, undefined, locale) : undefined}>
                {timed || ecbReference ? formatPrice(quote, locale) : (<><span className="text-gray-500">{na}</span><span className="block max-w-44 whitespace-normal text-sm font-normal text-gray-500">{t('markets.live.undatedPrice')}</span></>)}
            </td>
            <td className={`py-2.5 pl-2 text-right tabular-nums whitespace-nowrap ${changeClass}`}>
                {/* Sin fecha del proveedor tampoco hay cambio actual: el
                    precio ya se oculta como N/D y el % suelto se leía
                    como variación de hoy de otra sesión. */}
                {!showChange ? (
                    na
                ) : (
                    <>
                        <div>{formatQuoteChange(change, quote.decimals, locale)}</div>
                        <div className="text-sm">({formatQuoteChangePercent(changePercent, locale)}{locale === 'en' ? '%' : ' %'})</div>
                        {/* Base del cambio con su fecha de sesión: el % de
                            premercado se lee contra ESTE cierre, no contra
                            el precio regular de otra sesión. */}
                        {quote.changeReferenceDate ? (
                            <div className="whitespace-normal text-sm font-normal text-gray-500">{t('markets.live.changeBase', { date: dayFormatter.format(new Date(`${quote.changeReferenceDate}T12:00:00Z`)) })}</div>
                        ) : null}
                    </>
                )}
            </td>
        </tr>
    );
}

export function LiveMarketsPanel({ initial }: { initial: LiveMarketsResult | null }) {
    const t = useT();
    const locale = useLocale();
    // Caché selectiva por pestaña: la foto inicial solo trae el grupo
    // visible; cada pestaña se pide bajo demanda al abrirla y conserva su
    // foto (con su fetchedAt) para volver a ella sin red si sigue fresca.
    const [cache, setCache] = useState<LiveGroupsCache>(() => seedLiveGroupsCache(initial));
    const cacheRef = useRef(cache);
    const [active, setActive] = useState<LiveQuoteKind>('indice');
    const [loadingGroups, setLoadingGroups] = useState<ReadonlySet<LiveQuoteKind>>(new Set());
    const loadingRef = useRef<Set<LiveQuoteKind>>(new Set());
    const [failedGroups, setFailedGroups] = useState<ReadonlySet<LiveQuoteKind>>(new Set());
    // Reloj del rótulo de antigüedad: null hasta montar (hidratación); luego
    // late cada 30 s para que «hace N min» envejezca aunque fallen los refrescos.
    const [nowMs, setNowMs] = useState<number | null>(null);
    // Buscador visible de la lista larga: filtra la pestaña activa por
    // nombre traducido o símbolo, sin acentos ni mayúsculas.
    const [query, setQuery] = useState('');
    useEffect(() => {
        const tickClock = () => setNowMs(Date.now());
        tickClock();
        const timer = setInterval(tickClock, 30_000);
        return () => clearInterval(timer);
    }, []);

    const loadGroup = useCallback(async (kind: LiveQuoteKind, force = false) => {
        if (loadingRef.current.has(kind)) return;
        // Fresca en la caché selectiva: ni red ni Yahoo al volver a la pestaña.
        if (!force && isLiveGroupFresh(cacheRef.current[kind], Date.now(), POLL_MS)) return;
        loadingRef.current.add(kind);
        setLoadingGroups(new Set(loadingRef.current));
        try {
            const next = await getLiveMarketGroup(kind, true);
            // Also guard old cached/all-null responses during a rolling update.
            if (!hasLiveQuotes(next)) throw new Error('live_quotes_unavailable');
            cacheRef.current = mergeLiveGroupsCache(cacheRef.current, next);
            setCache(cacheRef.current);
            setFailedGroups((prev) => {
                if (!prev.has(kind)) return prev;
                const nextFailed = new Set(prev);
                nextFailed.delete(kind);
                return nextFailed;
            });
            setNowMs(Date.now());
        } catch {
            // Conservamos lo ultimo bueno de ESE grupo; la antigüedad por
            // fila sigue siendo honesta y las demás pestañas no se tocan.
            setFailedGroups((prev) => new Set(prev).add(kind));
        } finally {
            loadingRef.current.delete(kind);
            setLoadingGroups(new Set(loadingRef.current));
        }
    }, []);

    // Deep-link /mercados#futuro (etc.): abre esa subpestaña al llegar y
    // si el hash cambia con la página abierta. Sin esto, compartir el
    // enlace a Futuros/Divisas aterrizaba siempre en Índices.
    useEffect(() => {
        const openFromHash = () => {
            const key = window.location.hash.replace('#', '');
            const tab = TABS.find((item) => item.key === key);
            if (tab) {
                setActive(tab.key);
                void loadGroup(tab.key);
            }
        };
        openFromHash();
        window.addEventListener('hashchange', openFromHash);
        return () => window.removeEventListener('hashchange', openFromHash);
    }, [loadGroup]);

    const selectTab = useCallback((value: string) => {
        const tab = TABS.find((item) => item.key === value);
        if (!tab) return;
        setActive(tab.key);
        void loadGroup(tab.key);
        // Hash compartible sin salto de scroll: replaceState no dispara
        // hashchange, así que no pelea con el efecto de arriba.
        window.history.replaceState(null, '', `#${tab.key}`);
    }, [loadGroup]);

    useEffect(() => {
        // Solo se sondea el grupo visible: las pestañas no abiertas no
        // gastan red y las ya visitadas quedan en su caché selectiva.
        // Pestaña oculta: no sondear cotizaciones que nadie ve; al volver,
        // refrescar solo si la foto visible ya no está fresca. Mismo patrón
        // que CompanyHeaderQuote.
        const timer = setInterval(() => {
            if (document.visibilityState === 'visible') void loadGroup(active, true);
        }, POLL_MS);
        const onVisible = () => {
            if (document.visibilityState === 'visible') void loadGroup(active);
        };
        document.addEventListener('visibilitychange', onVisible);
        window.addEventListener('online', onVisible);
        return () => {
            clearInterval(timer);
            document.removeEventListener('visibilitychange', onVisible);
            window.removeEventListener('online', onVisible);
        };
    }, [active, loadGroup]);

    const activeEntry = cache[active];
    const hasAnyData = Object.values(cache).some((entry) => entry?.quotes.some((quote) => quote !== null));
    const refreshing = loadingGroups.has(active);
    const fetchedAt = activeEntry && validTime(activeEntry.fetchedAt) ? activeEntry.fetchedAt : 0;
    const fetchedDay = fetchedAt ? dayFormatter.format(fetchedAt) : null;
    return (
        <div className="mt-4">
            <div className="flex items-center justify-between gap-2 text-sm text-gray-500">
                <span role="status" aria-live="polite">
                    {!activeEntry
                        ? (refreshing ? t('common.states.loading') : hasAnyData ? '' : t('markets.live.providerUnavailable'))
                        : fetchedAt
                            ? t('markets.live.updatedAt', { time: timeFormatter.format(fetchedAt) })
                            : t('markets.live.noTime')}
                    {fetchedDay ? ` · ${fetchedDay}` : ''}
                    {failedGroups.has(active) && activeEntry ? t('markets.live.lastFailed') : ''}
                </span>
                <Button className="min-h-12 min-w-12" variant="ghost" size="sm" onClick={() => void loadGroup(active, true)} disabled={refreshing} aria-label={t('markets.live.refresh')}>
                    <RefreshCcw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />
                </Button>
            </div>
            <div className="mt-3">
                <label className="sr-only" htmlFor="mercados-buscador">{t('markets.live.searchLabel')}</label>
                <input
                    id="mercados-buscador"
                    type="search"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder={t('markets.live.searchPlaceholder')}
                    className="min-h-12 w-full rounded-lg border border-gray-800 bg-surface-1 px-3 text-base text-gray-100 placeholder:text-gray-500 focus:border-teal-400/50"
                />
            </div>
            <Tabs value={active} onValueChange={selectTab} className="mt-3 min-w-0">
                {/* Móvil (también 50+ que usa poco el móvil): pestañas que
                    saltan de línea, sin scroll horizontal, con toque de
                    48 px y texto base legible. */}
                <TabsList aria-label={t('markets.metaTitle')} className="flex flex-wrap">
                    {TABS.map((tab) => (
                        <TabsTrigger className="min-h-12 flex-1 whitespace-normal px-3 text-base" key={tab.key} value={tab.key}>{t(tab.label)}</TabsTrigger>
                    ))}
                </TabsList>
                {TABS.map((tab) => {
                    const entry = cache[tab.key];
                    const attempted = failedGroups.has(tab.key);
                    const loading = loadingGroups.has(tab.key);
                    return (
                        <TabsContent key={tab.key} value={tab.key}>
                            {tab.key === active ? (
                                <ActiveMarketTabContent
                                    tab={tab}
                                    entry={entry}
                                    attempted={attempted}
                                    loading={loading}
                                    hasAnyData={hasAnyData}
                                    query={query}
                                    nowMs={nowMs}
                                    locale={locale}
                                    dayFormatter={dayFormatter}
                                />
                            ) : null}
                        </TabsContent>
                    );
                })}
            </Tabs>
        </div>
    );
}

function ActiveMarketTabContent({
    tab,
    entry,
    attempted,
    loading,
    hasAnyData,
    query,
    nowMs,
    locale,
    dayFormatter,
}: {
    tab: (typeof TABS)[number];
    entry: LiveGroupsCache[LiveQuoteKind];
    attempted: boolean;
    loading: boolean;
    hasAnyData: boolean;
    query: string;
    nowMs: number | null;
    locale: ReturnType<typeof useLocale>;
    dayFormatter: Intl.DateTimeFormat;
}) {
    const t = useT();
    // Sin foto pero con intento fallido y datos en otra pestaña: filas N/D con
    // identidad, como un grupo vacío. Sin ningún dato en el panel manda el aviso.
    const showRows = Boolean(entry) || (attempted && hasAnyData);
    const allRows = useMemo(
        () => (showRows ? resolveGroupRows(tab.key, entry?.quotes ?? []) : []),
        [showRows, tab.key, entry?.quotes],
    );
    const normalizedRows = useMemo(
        () => allRows.map((row) => ({
            ...row,
            haystack: `${t(LIVE_QUOTE_INSTRUMENT_KEYS[row.spec.nameKey])} ${row.spec.symbol}`
                .toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''),
        })),
        [allRows, t],
    );
    const needle = useMemo(
        () => query.trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''),
        [query],
    );
    const rows = useMemo(
        () => (needle ? normalizedRows.filter(({ haystack }) => haystack.includes(needle)) : normalizedRows),
        [normalizedRows, needle],
    );
    const tableLabel = t('markets.live.tableCaption', { group: t(tab.label) });
    const groupFetchedAt = entry && validTime(entry.fetchedAt) ? entry.fetchedAt : 0;

    return (
        <>
            <span className="mb-1 inline-flex"><InfoTip label={t(tab.label)}><p>{t(tab.note)}</p><p>{t('markets.live.footer')}</p></InfoTip></span>
            {tab.key === 'divisa' ? (
                <div className="mb-3">
                    <PlainSummary nextStep={t('markets.live.fxNext')}>
                        {/* La cifra en lenguaje llano es la de la fila
                            EUR/USD (referencia BCE), nunca un ejemplo
                            fijo: sin referencia no se pinta ninguna cifra. */}
                        {(() => {
                            const eurUsd = entry?.quotes.find(
                                (quote) => quote?.symbol === 'EURUSD=X' && quote.source === 'ecb-reference' && quote.referenceDate,
                            );
                            return eurUsd?.referenceDate
                                ? t('markets.live.fxPlain', {
                                    rate: formatNumber(eurUsd.price, { minimumFractionDigits: 4, maximumFractionDigits: 4 }, undefined, locale),
                                    date: dayFormatter.format(new Date(`${eurUsd.referenceDate}T12:00:00Z`)),
                                })
                                : t('markets.live.fxPlainNoData');
                        })()}
                    </PlainSummary>
                </div>
            ) : null}
            {!entry && loading ? (
                <p role="status" className="py-2 text-sm text-gray-400">{t('common.states.loading')}</p>
            ) : showRows && needle && rows.length === 0 ? (
                <p role="status" className="py-2 text-sm text-gray-400">{t('markets.live.searchEmpty', { query: query.trim() })}</p>
            ) : showRows && !rows.some(({ quote }) => quote !== null) ? (
                <p role="status" className="py-2 text-sm text-gray-400">{t('markets.live.groupEmpty')}</p>
            ) : null}
            {rows.length > 0 ? (
                <OverflowScrollRegion label={tableLabel}>
                    <table className="w-full text-sm">
                        {/* Caption y cabeceras solo para lectores de pantalla: la tabla
                            no tenía nombre ni cabeceras de columna, y un lector leía
                            números sueltos sin saber qué eran. sr-only: el diseño visual
                            no cambia. */}
                        <caption className="sr-only">{tableLabel}</caption>
                        <thead className="sr-only">
                            <tr>
                                <th scope="col">{t('markets.live.columns.instrument')}</th>
                                <th scope="col">{t('markets.live.columns.price')}</th>
                                <th scope="col">{t('markets.live.columns.change')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map(({ spec, quote }) => (
                                <QuoteRow key={spec.symbol} spec={spec} quote={quote} fetchedAt={groupFetchedAt} nowMs={nowMs} />
                            ))}
                        </tbody>
                    </table>
                </OverflowScrollRegion>
            ) : null}
        </>
    );
}
