/**
 * Reconciliación de la tira OHLC de la ficha con la cabecera y el gráfico.
 *
 * Auditoría 2026-12-16 (UBER, y vale para cualquier ticker): cabecera en
 * premercado del 16-dic, serie del gráfico hasta el 14-dic y Apertura/
 * Máximo/Mínimo en N/D. Tres bloques, tres fechas, ninguna explicación:
 * la cotización traía precio pero sus métricas no venían fechadas, así
 * que la tira se anulaba entera aunque el gráfico sí tenía la vela de su
 * última sesión con OHLC completo.
 *
 * Regla única, general (sin parches por ticker):
 * 1. Métricas de la cotización solo si vienen fechadas (timestamp o
 *    sesión válida): se pintan con SU sesión declarada.
 * 2. Si no, OHLC de la última vela del gráfico, con su fecha declarada,
 *    siempre que la escala sea la misma que la de la cabecera (divisa
 *    del gráfico probada y coincidente; GBp = GBX). Nunca se mezcla una
 *    escala x100 en peniques con un precio en libras.
 * 3. Cierre anterior: el fechado de la cotización manda; si no hay, el
 *    cierre de la vela anterior a la usada, también fechado.
 * 4. Si la serie va por detrás de lo que la sesión de la cabecera exige
 *    (premercado del miércoles con serie hasta el lunes: falta el
 *    martes), se declara el desfase con ambas fechas. El desfase normal
 *    (premercado con serie hasta ayer) no genera ruido.
 *
 * Módulo puro: sin red ni formato, para probarlo con node --test.
 */

export type HeaderMetricBar = {
    date: string;
    open?: number | null;
    high?: number | null;
    low?: number | null;
    close: number;
};

export type HeaderMetricsInput = {
    quote: {
        open?: number | null;
        high?: number | null;
        low?: number | null;
        previousClose?: number | null;
        /** Sesión de las métricas tal como la declara el backend (fecha). */
        metricsSession?: string | null;
        /** Timestamp de las métricas: también las fecha. */
        metricsTimestamp?: number | null;
        previousCloseDate?: string | null;
        previousCloseTimestamp?: number | null;
        /** Día de negociación del precio de cabecera. */
        tradingDate?: string | null;
        priceSession?: string | null;
        currency?: string | null;
    } | null;
    history: HeaderMetricBar[];
    /** Divisa probada de las velas (chartFallbackCurrency); null = escala no probada. */
    chartCurrency: string | null;
};

export type HeaderMetrics = {
    open: number | null;
    high: number | null;
    low: number | null;
    previousClose: number | null;
    /** De dónde sale el OHLC pintado; 'none' = N/D honesto. */
    source: 'quote' | 'chart' | 'none';
    /** Sesión del OHLC pintado (null si source es 'none'). */
    sessionDate: string | null;
    /** Fecha del cierre anterior pintado. */
    previousDate: string | null;
    /** true si el cierre anterior es el fechado de la cotización. */
    previousFromQuote: boolean;
    /** Desfase serie/cabecera que hay que declarar, o null si es el normal. */
    chartLag: { chartDate: string; quoteDate: string } | null;
};

function positive(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null;
}

function validDay(value: unknown): string | null {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const parsed = new Date(`${value}T12:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : null;
}

/** OHLC positivo y coherente: un máximo bajo el mínimo anula ambos extremos. */
function saneOhlc(open: unknown, high: unknown, low: unknown): { open: number | null; high: number | null; low: number | null } {
    const o = positive(open);
    const h = positive(high);
    const l = positive(low);
    if (h !== null && l !== null && h < l) return { open: o, high: null, low: null };
    return { open: o, high: h, low: l };
}

function normalizeCurrency(currency: string | null | undefined): string | null {
    if (!currency) return null;
    if (currency === 'GBp') return 'GBX';
    if (currency === 'ZAc') return 'ZAC';
    return currency;
}

/** Día laborable anterior (sin calendario de festivos: ver chartLag). */
function previousWeekday(day: string): string {
    const date = new Date(`${day}T12:00:00Z`);
    do {
        date.setUTCDate(date.getUTCDate() - 1);
    } while (date.getUTCDay() === 0 || date.getUTCDay() === 6);
    return date.toISOString().slice(0, 10);
}

/**
 * La serie va por detrás de la cabecera más de lo normal. En premercado
 * o sesión regular la última vela exigible es la de la sesión anterior
 * (la de hoy puede no existir aún); en postmercado ya debería estar la
 * de hoy. Festivos: el día laborable anterior puede no haber tenido
 * sesión y la línea sale igual, pero solo declara dos fechas reales
 * («la serie llega hasta X, la cabecera es de Y»), nunca inventa una
 * sesión perdida.
 */
function chartLagOf(input: HeaderMetricsInput, lastBar: HeaderMetricBar | null): HeaderMetrics['chartLag'] {
    const tradingDate = validDay(input.quote?.tradingDate);
    const chartDate = lastBar ? validDay(lastBar.date) : null;
    if (!tradingDate || !chartDate || chartDate >= tradingDate) return null;
    const session = input.quote?.priceSession;
    if (session === 'post') return { chartDate, quoteDate: tradingDate };
    if (session === 'pre' || session === 'regular' || session === 'overnight') {
        return chartDate < previousWeekday(tradingDate) ? { chartDate, quoteDate: tradingDate } : null;
    }
    return null;
}

export function reconcileHeaderMetrics(input: HeaderMetricsInput): HeaderMetrics {
    const quote = input.quote;
    const history = input.history.filter((bar) => validDay(bar.date) !== null);
    const lastBar = history.at(-1) ?? null;
    const prevBar = history.at(-2) ?? null;
    const chartLag = chartLagOf(input, lastBar);

    // Cierre anterior fechado de la cotización: manda sobre el del gráfico
    // porque es el de la sesión inmediatamente anterior a la cabecera.
    const quotePrevious = positive(quote?.previousClose);
    const quotePreviousDate = validDay(quote?.previousCloseDate);
    const quotePreviousDated = quotePrevious !== null
        && (quotePreviousDate !== null || positive(quote?.previousCloseTimestamp) !== null);

    // La escala del gráfico solo vale si está probada y coincide con la de
    // la cabecera; sin cotización manda la del gráfico (es el fallback de
    // precio ya rotulado con esa misma divisa).
    const chartCurrency = normalizeCurrency(input.chartCurrency);
    const quoteCurrency = normalizeCurrency(quote?.currency);
    const sameScale = chartCurrency !== null && (quoteCurrency === null || quoteCurrency === chartCurrency);
    const chartPrevious = sameScale && prevBar ? positive(prevBar.close) : null;
    const previous = quotePreviousDated
        ? { value: quotePrevious, date: quotePreviousDate, fromQuote: true }
        : chartPrevious !== null && prevBar
            ? { value: chartPrevious, date: validDay(prevBar.date), fromQuote: false }
            : { value: null, date: null, fromQuote: false };

    // 1. Métricas fechadas de la cotización, con su sesión.
    const metricsSession = validDay(quote?.metricsSession);
    const metricsDated = quote !== null
        && (metricsSession !== null || positive(quote.metricsTimestamp) !== null);
    if (metricsDated) {
        const ohlc = saneOhlc(quote.open, quote.high, quote.low);
        if (ohlc.open !== null || ohlc.high !== null || ohlc.low !== null) {
            return {
                ...ohlc,
                previousClose: previous.value,
                source: 'quote',
                // Sin sesión válida pero con timestamp, la sesión es la del
                // día de negociación de la propia cotización.
                sessionDate: metricsSession ?? validDay(quote.tradingDate),
                previousDate: previous.date,
                previousFromQuote: previous.fromQuote,
                chartLag,
            };
        }
    }

    // 2. OHLC de la última vela, con la misma regla de escala.
    if (lastBar && sameScale) {
        const ohlc = saneOhlc(lastBar.open, lastBar.high, lastBar.low);
        if (ohlc.open !== null || ohlc.high !== null || ohlc.low !== null) {
            return {
                ...ohlc,
                previousClose: previous.value,
                source: 'chart',
                sessionDate: validDay(lastBar.date),
                previousDate: previous.date,
                previousFromQuote: previous.fromQuote,
                chartLag,
            };
        }
    }

    // 3. N/D honesto: solo sobrevive un cierre anterior fechado.
    return {
        open: null,
        high: null,
        low: null,
        previousClose: previous.value,
        source: 'none',
        sessionDate: null,
        previousDate: previous.date,
        previousFromQuote: previous.fromQuote,
        chartLag,
    };
}
