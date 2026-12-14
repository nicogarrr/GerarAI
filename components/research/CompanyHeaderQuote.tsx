'use client';

import { use, useEffect, useRef, useState, type ReactNode } from 'react';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { extendedQuoteLabel, quoteDate, quoteTime, quoteSessionDate, type ExtendedQuote } from '@/lib/market/extended-quote';
import { quoteSymbolFor } from '@/lib/market/quote-symbol';
import { chartFallbackCurrency } from '@/lib/market/chart-fallback-currency';
import { isClosedCandle } from '@/lib/market/candle-close';
import { CompanyTechnicalWorkspace } from './CompanyTechnicalWorkspace';
import PriceProvenanceLine from '@/components/common/PriceProvenanceLine';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

/**
 * Precio de cabecera en es-ES para todas las divisas («349,64 US$»). Antes el
 * USD seguía el estilo inglés por decisión de Instinct; Nico la revocó el
 * 29-oct-2026 para no mezclar formatos en la misma ficha.
 */
function headerMoney(fmt: Formatters, value: number | null | undefined, currency: string): string {
    return fmt.formatMoney(value, currency);
}

/** Variación en divisa: magnitudes < 0,01 con dígitos significativos (F35),
 *  nunca un «0» redondeado junto a un porcentaje distinto de cero (TEF:
 *  «0 · -0,06 %» cuando la variación real era -0,002 €). */
function headerChangeMoney(fmt: Formatters, value: number, currency: string): string {
    return fmt.formatPrice(value, currency, { signDisplay: 'exceptZero' });
}

// Las métricas de la franja se identifican por su nombre en español (las
// guardas leen esas filas); el texto visible sale de research.headerQuote.*.
const METRIC_KEYS = {
    Apertura: 'research.headerQuote.open',
    'Máximo': 'research.headerQuote.high',
    'Mínimo': 'research.headerQuote.low',
    'Cierre anterior': 'research.headerQuote.previousClose',
} as const;

/** One timestamped Yahoo payload supplies the price and all header metrics. */
export function CompanyHeaderQuote({
    snapshot,
    initialQuote,
    compact = false,
    defaultRange,
    defaultChartType,
    children,
}: {
    snapshot: CompanyMarketSnapshot;
    /**
     * Ranura entre el precio y la tira OHLC/gráfico: la jerarquía de la
     * primera pantalla es identidad → precio → decisión → detalle. La
     * decisión compacta (<xl) vive aquí para no empujar el precio bajo el
     * primer viewport ni quedar ella bajo el gráfico.
     */
    children?: ReactNode;
    defaultRange?: '1D' | '5D' | '1M' | '1A';
    defaultChartType?: 'line' | 'candles';
    /** Vistas secundarias: solo precio y variación; la franja OHLC y el gráfico viven en Resumen. */
    compact?: boolean;
    /** Lectura de cotizacion lanzada en servidor al conocer el listado (nunca rechaza: null = fallo). */
    initialQuote?: Promise<ExtendedQuote | null>;
}) {
    const t = useT();
    const locale = useLocale();
    const fmt = useFormat();
    const { formatMarketDate, formatPercent, na: NA } = fmt;
    // Una cotizacion de servidor valida evita la espera de hidratar + pedirla
    // desde el cliente. Sin ella (null/undefined) todo sigue como antes.
    const serverRead = initialQuote ? use(initialQuote) : null;
    const serverQuote = serverRead && serverRead.status !== 'unavailable' ? serverRead : null;
    const serverQuoteRef = useRef(serverQuote);
    const [quote, setQuote] = useState<ExtendedQuote | null>(serverQuote);
    // false hasta que la primera lectura termina (con precio o sin él): antes
    // de eso no hay «N/D» que declarar, solo una carga en curso.
    const [settled, setSettled] = useState(serverQuote !== null);
    // Pasados 4 s sin cotización, la cabecera cae al último cierre del gráfico.
    const [slow, setSlow] = useState(false);
    // Resolve the actual listing, never a naked non-US ticker's US namesake.
    const symbol = quoteSymbolFor({ exchange: snapshot.exchange ?? undefined, currency: snapshot.currency ?? undefined }, snapshot.ticker);
    const recoverListing = !symbol;
    const requestTicker = symbol ?? snapshot.ticker;
    useEffect(() => {
        let disposed = false;
        let inFlight = false;
        let lastRead = 0;
        let activeSession = true;
        const controller = new AbortController();
        // Solo la primera ejecucion para este simbolo puede usar la lectura de
        // servidor (ya sirve de lectura inicial); un cambio de simbolo la descarta.
        const seeded = serverQuoteRef.current;
        serverQuoteRef.current = null;
        if (seeded) {
            lastRead = Date.now();
            activeSession = seeded.session === 'regular' || seeded.session === 'pre' || seeded.session === 'post';
        } else {
            setQuote(null);
            setSettled(false);
        }
        const refresh = async (initial = false) => {
            // The first read always runs: a tab opened in the background (or a
            // headless browser) must not stay on N/D forever. Only the polling
            // pauses while hidden.
            if (!requestTicker || (!initial && document.visibilityState !== 'visible') || inFlight) return;
            if (!initial && Date.now() - lastRead < 300_000) return;
            lastRead = Date.now();
            inFlight = true;
            try {
                const response = await fetch(`/api/companies/${encodeURIComponent(requestTicker)}/extended-quote${recoverListing ? '?resolveListing=1' : ''}`, {
                    cache: 'no-store', signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
                });
                const value = response.ok ? await response.json() as ExtendedQuote : null;
                activeSession = value?.session === 'regular' || value?.session === 'pre' || value?.session === 'post';
                if (!disposed) {
                    setQuote(value?.status !== 'unavailable' ? value : null);
                    setSettled(true);
                }
            } catch {
                if (!disposed) {
                    setQuote(null); // No stale-on-error price.
                    setSettled(true);
                }
            } finally { inFlight = false; }
        };
        if (!seeded) void refresh(true);
        // Closed sessions need a low-frequency recovery read: no exchange
        // calendar is supplied by the API, so never guess opening hours or
        // freeze a tab forever after a weekend/error.
        const interval = window.setInterval(() => {
            if (activeSession || Date.now() - lastRead >= 1_800_000) void refresh();
        }, 300_000);
        const onVisibility = () => { if (document.visibilityState === 'visible') void refresh(); };
        document.addEventListener('visibilitychange', onVisibility);
        return () => {
            disposed = true;
            controller.abort();
            window.clearInterval(interval);
            document.removeEventListener('visibilitychange', onVisibility);
        };
    }, [requestTicker, recoverListing]);
    useEffect(() => {
        if (settled) return;
        const timer = window.setTimeout(() => setSlow(true), 4000);
        return () => window.clearTimeout(timer);
    }, [settled, requestTicker]);
    const quoteCurrency = quote?.currency ?? null;
    const label = extendedQuoteLabel(quote, locale);
    const showPrice = label !== NA && quote?.price != null && isValidCurrencyCode(quoteCurrency);
    const signBase = quote?.change ?? quote?.change_percent ?? 0;
    // Fallback honesto: último cierre de las velas del gráfico (mismo dato que
    // pinta el gráfico), rotulado con su fecha. Nunca se presenta como precio en
    // vivo ni se rellenan métricas que la vela no trae.
    const last = snapshot.history.at(-1) ?? null;
    const prev = snapshot.history.at(-2) ?? null;
    const fallbackPrice = last?.close ?? null;
    // Listados en subunidad (LSE en peniques GBX, .JO, .TA): las velas no traen
    // divisa propia; solo hay fallback si el maestro ya declara la subunidad
    // (la misma divisa que rotula el gráfico). Con la unidad grande (GBP en un
    // .L) la escala sería ambigua (x100): sin fallback.
    const fallbackCurrency = chartFallbackCurrency({ ticker: snapshot.ticker, symbol, exchange: snapshot.exchange, currency: snapshot.currency, candleCurrency: snapshot.historyCurrency });
    const useFallback = !showPrice && (slow || settled) && fallbackPrice != null && isValidCurrencyCode(fallbackCurrency);
    // La vela de hoy puede ser parcial (sesión abierta): solo es «cierre» si su
    // mercado ya cerró (huso y hora de cierre del propio listado); si no, se
    // rotula «Última vela».
    const lastIsClose = last != null && isClosedCandle(last.date, { symbol: symbol ?? snapshot.ticker, currency: snapshot.currency });
    const loading = !settled && !useFallback;
    // Con fallback, la divisa es la del listado; con cotización real, la suya.
    const currency: string = (useFallback ? fallbackCurrency : quoteCurrency) ?? '';
    const hasDatedMetrics = !!quote?.metrics_timestamp && !!quote.metrics_session;
    return (
        <div className="flex w-full flex-col gap-4" data-testid="company-header-quote">
            <div data-testid="company-header-price-block">
                <p className="text-sm font-medium text-gray-400">{showPrice ? label : useFallback ? `${lastIsClose ? t('research.headerQuote.chartClose') : t('research.headerQuote.chartLastCandle')} · ${formatMarketDate(last!.date)}` : loading ? '\u00a0' : NA}</p>
                {showPrice && quote ? <div><PriceProvenanceLine provenance={{ source: quote.source, timestamp: quote.timestamp }} /></div> : useFallback && last ? <div><PriceProvenanceLine provenance={{ date: last.date }} /></div> : null}
                <div className={compact ? 'min-h-10 text-3xl font-semibold tracking-tight text-gray-100 sm:min-h-12' : 'min-h-10 text-4xl font-semibold tracking-tight text-gray-100 sm:min-h-12 sm:text-5xl'} aria-busy={loading || undefined}>
                    {showPrice ? headerMoney(fmt, quote!.price, currency) : useFallback ? headerMoney(fmt, fallbackPrice, fallbackCurrency!) : loading ? (
                        <>
                            <span className="sr-only">{t('research.headerQuote.loadingPrice')}</span>
                            <span aria-hidden="true" className="block h-10 w-44 animate-pulse rounded bg-gray-800 sm:h-12" />
                        </>
                    ) : NA}
                </div>
                {/* Reserve the variation row while loading, flat or unavailable.
                    Late quotes must not move content or trigger scroll anchoring. */}
                <div className="flow-root min-h-9" data-testid="company-header-quote-status">
                    {showPrice && quote && quote.session !== 'cerrado' && (quote.change != null || quote.change_percent != null) && signBase !== 0 ? (
                        <div className={`mt-2 inline-flex w-fit items-center rounded-full px-2.5 py-1 text-sm font-medium ${signBase > 0 ? 'bg-emerald-500/10 text-emerald-300' : signBase < 0 ? 'bg-red-500/10 text-red-300' : 'bg-gray-800 text-gray-300'}`}>
                            {[
                                quote.change != null ? headerChangeMoney(fmt, quote.change, currency) : null,
                                quote.change_percent != null ? formatPercent(quote.change_percent, { fromRatio: false, digits: 2, signDisplay: 'always' }) : null,
                            ].filter(Boolean).join(' · ')}
                        </div>
                    ) : null}
                    {showPrice && quote && quote.session === 'cerrado' && quote.price_session && quote.price_session !== 'regular' && (quote.change != null || quote.change_percent != null) && signBase !== 0 ? (
                        // Precio post/pre-cierre con mercado cerrado: la variación
                        // que cuadra con ESE precio es contra el cierre regular
                        // (quote.change), etiquetada. Antes se pintaba la del
                        // cierre diario (close_change) bajo el precio post-cierre
                        // sin decirlo: UBER 60,49 con −0,18/−0,30 % del cierre (A22).
                        <div data-testid="extended-change">
                            <div className={`mt-2 inline-flex w-fit items-center rounded-full px-2.5 py-1 text-sm font-medium ${signBase > 0 ? 'bg-emerald-500/10 text-emerald-300' : 'bg-red-500/10 text-red-300'}`}>
                                {[
                                    t('research.headerQuote.vsRegularClose'),
                                    quote.change != null ? headerChangeMoney(fmt, quote.change, currency) : null,
                                    quote.change_percent != null ? formatPercent(quote.change_percent, { fromRatio: false, digits: 2, signDisplay: 'always' }) : null,
                                ].filter(Boolean).join(' · ')}
                            </div>
                        </div>
                    ) : showPrice && quote && quote.session === 'cerrado' && quote.close_change_percent != null && quote.close_change_date && quote.close_change_previous_date ? (
                        <div data-testid="close-change">
                            <div className={`mt-2 inline-flex w-fit items-center rounded-full px-2.5 py-1 text-sm font-medium ${quote.close_change_percent > 0 ? 'bg-emerald-500/10 text-emerald-300' : quote.close_change_percent < 0 ? 'bg-red-500/10 text-red-300' : 'bg-gray-800 text-gray-300'}`}>
                                {[
                                    t('research.headerQuote.closeChangeLabel', { date: formatMarketDate(quote.close_change_date) }),
                                    quote.close_change != null ? headerChangeMoney(fmt, quote.close_change, currency) : null,
                                    formatPercent(quote.close_change_percent, { fromRatio: false, digits: 2, signDisplay: 'always' }),
                                ].filter(Boolean).join(' · ')}
                            </div>
                        </div>
                    ) : null}
                    {/* N/D nunca silencioso (regla de Nico): con fallback se rotula
                        la vela y, con o sin él, la cabecera declara por qué no hay
                        precio en vivo. Sin la segunda rama, un listado cuya lectura
                        falla y cuya escala no permite fallback (CGEO.L en prod,
                        9-nov-2026) quedaba en «N/D» desnudo, sin motivo. */}
                    {useFallback || (settled && !showPrice) ? <p className="mt-1 text-sm text-gray-400">{t('research.headerQuote.liveUnavailable')}</p> : null}
                </div>
            </div>
            {children}
            {compact ? null : <div className="min-w-0 max-w-full">
                <dl className="grid min-w-0 grid-cols-2 gap-x-3 border-y border-gray-800 sm:grid-cols-4 sm:gap-x-0 sm:divide-x sm:divide-gray-800" data-testid="company-metric-strip">
                    {(useFallback ? [
                        ['Apertura', last?.open ?? null],
                        ['Máximo', last?.high ?? null],
                        ['Mínimo', last?.low ?? null],
                        ['Cierre anterior', prev?.close ?? null],
                    ] : [
                        ['Apertura', hasDatedMetrics ? quote!.open : null],
                        ['Máximo', hasDatedMetrics ? quote!.high : null],
                        ['Mínimo', hasDatedMetrics ? quote!.low : null],
                        ['Cierre anterior', quote?.previous_close_timestamp || quote?.previous_close_date ? quote.previous_close : null],
                    ]).map(([metricLabel, value]) => (
                        <div className="min-w-0 py-3 sm:px-3 sm:first:pl-0" key={String(metricLabel)}>
                            <dt className="text-sm text-gray-400">{t(METRIC_KEYS[String(metricLabel) as keyof typeof METRIC_KEYS])}</dt>
                            <dd className="mt-1 break-words text-base font-medium text-gray-100">{loading ? <span aria-hidden="true" className="inline-block h-4 w-16 animate-pulse rounded bg-gray-800 align-middle" /> : value == null || !isValidCurrencyCode(currency) ? NA : headerMoney(fmt, value as number, currency)}</dd>
                            {useFallback && metricLabel === 'Cierre anterior' && prev ? <dd className="break-words text-sm text-gray-400">{formatMarketDate(prev.date)}</dd> : null}
                            {!useFallback && metricLabel === 'Cierre anterior' && (quote?.previous_close_timestamp || quote?.previous_close_date) ? <dd className="break-words text-sm text-gray-400">{quote.previous_close_timestamp ? `${quoteDate(quote.previous_close_timestamp, locale)} · ${quoteTime(quote.previous_close_timestamp, locale)}` : quoteSessionDate(quote.previous_close_date, locale)}</dd> : null}
                        </div>
                    ))}
                </dl>
            </div>}
            {compact ? null : <CompanyTechnicalWorkspace snapshot={snapshot} defaultRange={defaultRange} defaultChartType={defaultChartType} />}
        </div>
    );
}
