'use client';

import { use, useEffect, useRef, useState, type ReactNode } from 'react';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { extendedQuoteLabel, headerQuoteOrNull, matchesDailyClose, quoteChangeBasis, quoteDate, quoteTime, quoteSessionDate, type ExtendedQuote } from '@/lib/market/extended-quote';
import { priceProvenanceEnabled } from '@/lib/market/price-provenance';
import { quoteSymbolFor } from '@/lib/market/quote-symbol';
import { chartFallbackCurrency } from '@/lib/market/chart-fallback-currency';
import { cleanHeaderHistory, reconcileHeaderMetrics } from '@/lib/market/header-metrics';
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

/**
 * Sesion con negociacion en curso a efectos de sondeo. La nocturna 23/5
 * viaja en `price_session` (el backend deja `session` en 'cerrado': Yahoo
 * no anuncia overnight), asi que mirar solo `session` dejaba la cabecera
 * overnight sin sondear hasta el rescate de 30 min, mientras la linea
 * extendida de cartera/watchlist y el grafico declaraban otra hora.
 */
function quoteSessionActive(quote: ExtendedQuote | null | undefined): boolean {
    if (!quote) return false;
    if (quote.session === 'regular' || quote.session === 'pre' || quote.session === 'post') return true;
    return quote.price_session === 'overnight';
}

// Una lectura recién descargada puede traer una operación anterior. Al cambiar
// de sesión sí puede corresponder volver al cierre regular.
function latestReading(current: ExtendedQuote | null, next: ExtendedQuote): ExtendedQuote | null {
    if (current && (next.fetched_at ?? 0) < (current.fetched_at ?? 0)) return current;
    const valid = headerQuoteOrNull(next);
    if (current && valid && current.listing_symbol === valid.listing_symbol
        && current.currency === valid.currency && current.session === valid.session
        && current.price_session === valid.price_session
        && (valid.timestamp ?? 0) < (current.timestamp ?? 0)) return current;
    return valid;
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
    const serverQuote = headerQuoteOrNull(serverRead);
    // Resolve the actual listing, never a naked non-US ticker's US namesake.
    const symbol = quoteSymbolFor({ exchange: snapshot.exchange ?? undefined, currency: snapshot.currency ?? undefined }, snapshot.ticker);
    const recoverListing = !symbol;
    const requestTicker = symbol ?? snapshot.ticker;
    // La semilla va atada a SU símbolo y NO se consume al primer efecto:
    // consumirla hacía que el doble montaje de React (StrictMode) o un
    // re-efecto en arranque frío la descartara, pintara N/D un instante y
    // relanzara la lectura que el servidor ya había hecho (carrera de
    // arranque frío en la ficha). Un cambio de símbolo sí la descarta.
    const serverQuoteRef = useRef<{ ticker: string; quote: ExtendedQuote | null }>({ ticker: requestTicker, quote: serverQuote });
    const [quote, setQuote] = useState<ExtendedQuote | null>(serverQuote);
    // false hasta que la primera lectura termina (con precio o sin él): antes
    // de eso no hay «N/D» que declarar, solo una carga en curso.
    const [settled, setSettled] = useState(serverQuote !== null);
    // Pasados 4 s sin cotización, la cabecera cae al último cierre del gráfico.
    const [slow, setSlow] = useState(false);
    // Navegación interna (otra pestaña u otra ficha) sin remontar: el estado
    // inicial solo se siembra al montar, así que sin este ajuste la cabecera
    // pintaba el precio y la variación del símbolo anterior bajo el nuevo
    // ticker hasta que el efecto limpiaba, y una semilla de servidor más
    // fresca al cambiar de pestaña se descartaba hasta el siguiente sondeo.
    // Ajuste durante el render (patrón de React para estado derivado de
    // props): nunca llega a pintarse la cotización de otro símbolo, y una
    // semilla más nueva que la cotización en pantalla la sustituye sin
    // retroceder frente a un sondeo de cliente más reciente.
    const [seedIdentity, setSeedIdentity] = useState({ ticker: requestTicker, fetchedAt: serverQuote?.fetched_at ?? 0 });
    if (seedIdentity.ticker !== requestTicker) {
        setSeedIdentity({ ticker: requestTicker, fetchedAt: serverQuote?.fetched_at ?? 0 });
        setQuote(serverQuote);
        setSettled(serverQuote !== null);
        setSlow(false);
    } else if (serverQuote && (serverQuote.fetched_at ?? 0) > seedIdentity.fetchedAt) {
        // La identidad avanza aunque no se adopte (sondeo más fresco): si
        // luego ese sondeo declara «unavailable», la semilla vieja no debe
        // resucitar el precio que el proveedor acaba de retirar.
        setSeedIdentity({ ticker: requestTicker, fetchedAt: serverQuote.fetched_at ?? 0 });
        if ((serverQuote.fetched_at ?? 0) >= (quote?.fetched_at ?? 0)) {
            setQuote(latestReading(quote, serverQuote));
            setSettled(true);
        }
    }
    // La ref de semilla sigue a la navegación: solo guardaba la del montaje
    // y, al cambiar de ticker, el efecto de sondeo borraba la cotización
    // recién sembrada para el nuevo símbolo. Sin array de dependencias a
    // propósito: la identidad de serverQuote cambia en cada render cuando
    // headerQuoteOrNull copia el objeto, y meterla en el efecto de sondeo
    // lo relanzaría (y su lectura inicial) en cada render.
    useEffect(() => {
        if (serverQuoteRef.current.ticker !== requestTicker
            || (serverQuote && (serverQuote.fetched_at ?? 0) > (serverQuoteRef.current.quote?.fetched_at ?? 0))) {
            serverQuoteRef.current = { ticker: requestTicker, quote: serverQuote };
        }
    });
    useEffect(() => {
        let disposed = false;
        let inFlight = false;
        let lastRead = 0;
        let activeSession = true;
        const controller = new AbortController();
        // Solo la lectura de servidor de ESTE símbolo sirve de semilla; un
        // cambio de símbolo la descarta. No se consume: ver serverQuoteRef.
        const seeded = serverQuoteRef.current.ticker === requestTicker ? serverQuoteRef.current.quote : null;
        if (seeded) {
            // La edad manda desde que el servidor leyó el dato (fetched_at),
            // no desde el montaje: con la edad reiniciada al montar y un
            // sondeo de 5 min, la hora de premercado se quedaba 5-10 min
            // vieja en pantalla aunque el backend cachea solo 60 s.
            lastRead = typeof seeded.fetched_at === 'number' && seeded.fetched_at > 0
                ? Math.min(Date.now(), seeded.fetched_at * 1000)
                : Date.now();
            activeSession = quoteSessionActive(seeded);
            setQuote((current) => current ?? seeded);
            setSettled(true);
        } else {
            setQuote(null);
            setSettled(false);
        }
        const refresh = async (initial = false) => {
            // The first read always runs: a tab opened in the background (or a
            // headless browser) must not stay on N/D forever. Only the polling
            // pauses while hidden.
            if (!requestTicker || (!initial && document.visibilityState !== 'visible') || inFlight) return;
            // 15 s: la caché compartida del backend es de 12 s; sondear
            // más rápido solo devolvería la misma foto.
            if (!initial && Date.now() - lastRead < 15_000) return;
            lastRead = Date.now();
            inFlight = true;
            try {
                const response = await fetch(`/api/companies/${encodeURIComponent(requestTicker)}/extended-quote${recoverListing ? '?resolveListing=1' : ''}`, {
                    cache: 'no-store', signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
                });
                const value = response.ok ? await response.json() as ExtendedQuote : null;
                // Un fallo o una respuesta sin precio no deben dejar la ficha
                // esperando media hora si acaba de abrir el mercado.
                activeSession = !value || value.status === 'unavailable' || quoteSessionActive(value);
                if (!disposed) {
                    // HTTP fallido = error transitorio: se conserva el último
                    // precio fechado (ver catch). Respuesta válida manda,
                    // incluido su «unavailable» explícito.
                    if (value) setQuote(current => latestReading(current, value));
                    setSettled(true);
                }
            } catch {
                activeSession = true;
                if (!disposed) {
                    // Un error transitorio (arranque frío del motor) no borra
                    // el último precio bueno: su etiqueta ya lo fecha con su
                    // hora real, y borrarlo dejaba un N/D persistente junto
                    // a un gráfico con velas. Solo una respuesta explícita
                    // «unavailable» del proveedor limpia el precio (arriba).
                    setSettled(true);
                }
            } finally { inFlight = false; }
        };
        // Sin semilla se lee ya; con semilla vieja (fetched_at de hace más
        // de 15 s, p. ej. HTML cacheado) también, sin esperar al intervalo.
        if (!seeded || Date.now() - lastRead >= 15_000) void refresh(true);
        // Closed sessions need a low-frequency recovery read: no exchange
        // calendar is supplied by the API, so never guess opening hours or
        // freeze a tab forever after a weekend/error. El intervalo es de
        // 20 s en sesión activa (pre/regular/post/overnight) con la
        // pestaña visible: la hora pintada nunca pasa de ~20 s sin
        // refrescar y la caché compartida (12 s) evita multiplicar
        // llamadas entre usuarios. En cerrado solo sale la lectura de
        // recuperación cada 30 min; oculta, refresh() no sale.
        const interval = window.setInterval(() => {
            if (activeSession || Date.now() - lastRead >= 1_800_000) void refresh();
        }, 20_000);
        const onVisibility = () => { if (document.visibilityState === 'visible') void refresh(); };
        document.addEventListener('visibilitychange', onVisibility);
        window.addEventListener('online', onVisibility);
        return () => {
            disposed = true;
            controller.abort();
            window.clearInterval(interval);
            document.removeEventListener('visibilitychange', onVisibility);
            window.removeEventListener('online', onVisibility);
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
    const basis = showPrice && quote && (quote.change != null || quote.change_percent != null) && signBase !== 0
        ? quoteChangeBasis(quote) : null;
    // Fallback honesto: último cierre de las velas del gráfico (mismo dato que
    // pinta el gráfico), rotulado con su fecha. Nunca se presenta como precio en
    // vivo ni se rellenan métricas que la vela no trae.
    // Misma serie limpia que gráfico y tira OHLC: la última barra cruda
    // podía ser una duplicada, desordenada o con cierre corrupto que el
    // gráfico descarta, y el fallback rotulaba otra sesión que la pintada.
    const last = cleanHeaderHistory(snapshot.history).at(-1) ?? null;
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
    // Tira OHLC reconciliada con cabecera y gráfico (header-metrics):
    // métricas fechadas de la cotización o, si no vienen fechadas, el
    // OHLC de la última vela con su sesión declarada. Antes la tira
    // entera caía a N/D junto a un gráfico que sí tenía esa vela
    // (UBER 16-dic: premercado de hoy, serie hasta el 14, OHLC N/D).
    const metrics = reconcileHeaderMetrics({
        // Con fallback el precio es la vela: la tira entera sale de la
        // misma serie y escala, sin campos sueltos de la cotización.
        quote: quote && !useFallback ? {
            open: quote.open, high: quote.high, low: quote.low,
            previousClose: quote.previous_close,
            metricsSession: quote.metrics_session, metricsTimestamp: quote.metrics_timestamp,
            previousCloseDate: quote.previous_close_date,
            previousCloseTimestamp: quote.previous_close_timestamp,
            tradingDate: quote.trading_date, priceSession: quote.price_session,
            currency: quote.currency,
        } : null,
        history: snapshot.history,
        chartCurrency: fallbackCurrency,
    });
    // Con fallback, la divisa es la del listado; con cotización real, la
    // suya. Mientras la cotización carga, el OHLC de la vela ya viene en
    // el snapshot: se pinta con la divisa del gráfico en vez de esconder
    // tras un skeleton un dato que la ficha ya tiene (ASTS: tira en
    // skeleton junto a un gráfico con velas hasta que respondía la
    // cotización). El precio sí sigue en skeleton: aún no hay cotización.
    const currency: string = (useFallback || (loading && metrics.source === 'chart') ? fallbackCurrency : quoteCurrency) ?? '';
    const datedPrevious = metrics.previousDate !== null || (metrics.previousFromQuote && !!quote?.previous_close_timestamp);
    // Una sola línea de trazabilidad para la tira: sesión del OHLC y, si
    // la serie va por detrás de la cabecera más de lo normal, ambas
    // fechas. Con fallback el precio ya rotula la vela: no se duplica.
    const metricsLine = useFallback ? null
        : metrics.chartLag && metrics.source === 'chart' && metrics.sessionDate
            ? t('research.headerQuote.metricsChartLag', {
                session: formatMarketDate(metrics.sessionDate),
                chartDate: formatMarketDate(metrics.chartLag.chartDate),
                quoteDate: formatMarketDate(metrics.chartLag.quoteDate),
            })
            : metrics.chartLag
                ? t('research.headerQuote.chartLag', {
                    chartDate: formatMarketDate(metrics.chartLag.chartDate),
                    quoteDate: formatMarketDate(metrics.chartLag.quoteDate),
                })
                : metrics.source === 'chart' && metrics.sessionDate
                    ? t('research.headerQuote.metricsChart', { session: formatMarketDate(metrics.sessionDate) })
                    : metrics.source === 'quote' && metrics.sessionDate
                        ? t('research.headerQuote.metricsSession', { session: formatMarketDate(metrics.sessionDate) })
                        : null;
    return (
        <div className="flex w-full flex-col gap-4" data-testid="company-header-quote">
            <div className="@container/quote" data-testid="company-header-price-block">
                {/* A delayed session label can wrap to two lines on mobile. */}
                <p className="min-h-12 text-sm font-medium text-gray-400 sm:min-h-5">{showPrice ? label : useFallback ? `${lastIsClose ? t('research.headerQuote.chartClose') : t('research.headerQuote.chartLastCandle')} · ${formatMarketDate(last!.date)}` : loading ? '\u00a0' : NA}</p>
                {priceProvenanceEnabled() ? (
                    <div className="min-h-12 @min-[21rem]/quote:min-h-7">
                        {showPrice && quote ? <PriceProvenanceLine provenance={{ source: quote.source, timestamp: quote.timestamp }} />
                            : useFallback && last ? <PriceProvenanceLine provenance={{ date: last.date }} /> : null}
                    </div>
                ) : null}
                <div className={compact ? 'min-h-10 text-3xl font-semibold tracking-tight text-gray-100 sm:min-h-12' : 'min-h-10 text-4xl font-semibold tracking-tight text-gray-100 sm:min-h-12 sm:text-5xl'} aria-busy={loading || undefined}>
                    {showPrice ? headerMoney(fmt, quote!.price, currency) : useFallback ? headerMoney(fmt, fallbackPrice, fallbackCurrency!) : loading ? (
                        <>
                            <span className="sr-only">{t('research.headerQuote.loadingPrice')}</span>
                            <span aria-hidden="true" className="block h-10 w-44 animate-pulse rounded bg-gray-800 sm:h-12" />
                        </>
                    ) : NA}
                </div>
                {/* Mobile: badge (2rem), two close lines (2rem) and top gap (.25rem).
                    On wider screens the badge and the close fit on one row. */}
                <div className="flow-root min-h-17 sm:min-h-9" data-testid="company-header-quote-status">
                    {basis && quote ? (
                        <div data-testid={basis.regular ? 'regular-change' : 'extended-change'} className="mt-1 flex flex-wrap items-center gap-x-2 text-sm tabular-nums">
                            <span className={`inline-flex w-fit items-center rounded-full px-2.5 py-1 font-medium ${signBase > 0 ? 'bg-emerald-500/10 text-emerald-300' : signBase < 0 ? 'bg-red-500/10 text-red-300' : 'bg-gray-800 text-gray-300'}`}>
                                {[
                                    quote.change != null ? headerChangeMoney(fmt, quote.change, currency) : null,
                                    quote.change_percent != null ? formatPercent(quote.change_percent, { fromRatio: false, digits: 2, signDisplay: 'always' }) : null,
                                ].filter(Boolean).join(' · ')}
                            </span>
                            <span className="leading-4 text-gray-400">
                                {basis.regular ? t('research.headerQuote.previousClose') : t('research.headerQuote.vsRegularClose')}{' '}
                                <span className="block sm:inline">{fmt.formatPrice(basis.price, currency)} · {quoteSessionDate(basis.day, locale)}</span>
                            </span>
                        </div>
                    ) : showPrice && quote && quote.session === 'cerrado' && quote.price_session === 'regular'
                        && quote.close_change_percent != null && quote.close_change_date && quote.close_change_previous_date
                        && matchesDailyClose(quote, symbol, snapshot.currency) ? (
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
                {metricsLine ? <p className="pb-1 text-sm text-gray-400" data-testid="company-header-metrics-session">{metricsLine}</p> : null}
                <dl className="grid min-w-0 grid-cols-2 gap-x-3 border-y border-gray-800 sm:grid-cols-4 sm:gap-x-0 sm:divide-x sm:divide-gray-800" data-testid="company-metric-strip">
                    {([
                        ['Apertura', metrics.open],
                        ['Máximo', metrics.high],
                        ['Mínimo', metrics.low],
                        ['Cierre anterior', metrics.previousClose],
                    ] as const).map(([metricLabel, value]) => (
                        <div className="min-w-0 py-3 sm:px-3 sm:first:pl-0" key={String(metricLabel)}>
                            <dt className="text-sm text-gray-400">{metricLabel === 'Cierre anterior' && metrics.previousCloseLabel === 'regular'
                                ? t('research.headerQuote.regularClose')
                                : metricLabel === 'Cierre anterior' && metrics.previousCloseLabel === 'series-previous'
                                    ? t('research.headerQuote.previousSeriesClose')
                                    : t(METRIC_KEYS[String(metricLabel) as keyof typeof METRIC_KEYS])}</dt>
                            <dd className={`mt-1 break-words text-base font-medium text-gray-100 ${metricLabel === 'Cierre anterior' && !datedPrevious ? 'pb-6 sm:pb-5' : ''}`}>{loading && value == null ? <span aria-hidden="true" className="inline-block h-4 w-16 animate-pulse rounded bg-gray-800 align-middle" /> : value == null || !isValidCurrencyCode(currency) ? NA : headerMoney(fmt, value as number, currency)}</dd>
                            {metricLabel === 'Cierre anterior' && metrics.previousFromQuote && quote?.previous_close_timestamp ? <dd className="break-words text-sm text-gray-400">{`${quoteDate(quote.previous_close_timestamp, locale)} · ${quoteTime(quote.previous_close_timestamp, locale)}`}</dd>
                                : metricLabel === 'Cierre anterior' && metrics.previousDate ? <dd className="break-words text-sm text-gray-400">{quoteSessionDate(metrics.previousDate, locale)}</dd> : null}
                        </div>
                    ))}
                </dl>
            </div>}
            {compact ? null : <CompanyTechnicalWorkspace snapshot={snapshot} defaultRange={defaultRange} defaultChartType={defaultChartType} headerQuote={showPrice ? quote : null} />}
        </div>
    );
}
