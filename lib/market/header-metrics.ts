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
 * 2. Si no, OHLC de la última vela del gráfico CON OHLC completo, con
 *    su fecha declarada, siempre que la escala sea la misma que la de
 *    la cabecera (divisa del gráfico probada y coincidente; GBp = GBX).
 *    Nunca se mezcla una escala x100 en peniques con un precio en
 *    libras. La última barra puede venir solo con cierre (sesión en
 *    curso sin OHLC servido) mientras la anterior sí trae su vela: la
 *    tira salía entera en N/D junto a un gráfico con velas. Se pinta
 *    esa vela completa con SU sesión, nunca como si fuera la de hoy.
 * 3. Cierre anterior: el fechado de la cotización manda; si no hay, el
 *    cierre de la vela anterior a la usada, también fechado. La etiqueta
 *    sale de las fechas, no de la sesión a secas: en premercado el
 *    `previous_close` del backend ES el último cierre regular (la misma
 *    cifra que la cabecera pinta como «vs cierre regular»), así que la
 *    tira lo rotula «Cierre regular»; llamarlo «anterior» junto al OHLC
 *    de esa misma sesión era confuso e incorrecto. Solo es «anterior»
 *    si su fecha es anterior a la sesión del OHLC pintado.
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
    /**
     * Cómo rotular ese cierre: 'regular' si es el cierre de la sesión del
     * OHLC (o posterior, p. ej. premercado con la serie por detrás),
     * 'series-previous' si es la vela previa de la serie diaria y
     * 'previous' en el resto (anterior de verdad a la sesión del OHLC).
     */
    previousCloseLabel: 'previous' | 'regular' | 'series-previous';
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

function previousCloseLabelOf(
    previous: { date: string | null; fromQuote: boolean },
    sessionDate: string | null,
    priceSession: string | null | undefined,
): HeaderMetrics['previousCloseLabel'] {
    if (!previous.fromQuote && previous.date !== null) return 'series-previous';
    // Fechas manda: un cierre de la sesión del OHLC (o posterior a ella)
    // no es «anterior» a esa sesión; es su cierre regular.
    if (previous.date !== null && sessionDate !== null && previous.date >= sessionDate) return 'regular';
    // Sin fecha del cierre pero en premercado: por contrato del backend
    // el previous_close de la cotización es el último cierre regular
    // completado, el mismo de la base «vs cierre regular» de la cabecera.
    if (previous.fromQuote && priceSession === 'pre') return 'regular';
    return 'previous';
}

/**
 * Misma limpieza que el gráfico (cleanBars en lib/market/technical):
 * fecha válida, cierre finito y positivo, orden por fecha y, ante
 * fechas duplicadas, gana la última aparición. Sin el cierre válido la
 * tira y el precio fallback de cabecera leían una barra (cierre 0 o
 * corrupto, o la última sin ordenar) que el gráfico ya había
 * descartado: cabecera y gráfico enseñaban sesiones distintas.
 */
export function cleanHeaderHistory(history: readonly HeaderMetricBar[]): HeaderMetricBar[] {
    const byDate = new Map<string, HeaderMetricBar>();
    for (const bar of history) {
        const day = validDay(bar.date);
        if (day !== null && positive(bar.close) !== null) byDate.set(day, bar);
    }
    return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

export function reconcileHeaderMetrics(input: HeaderMetricsInput): HeaderMetrics {
    const quote = input.quote;
    const history = cleanHeaderHistory(input.history);
    const lastBar = history.at(-1) ?? null;
    const chartLag = chartLagOf(input, lastBar);
    // Última vela con OHLC completo y coherente; si ninguna lo trae, la
    // última barra tal cual (puede aportar una apertura suelta honesta).
    let chartIndex = -1;
    for (let i = history.length - 1; i >= 0; i--) {
        const ohlc = saneOhlc(history[i].open, history[i].high, history[i].low);
        if (ohlc.open !== null && ohlc.high !== null && ohlc.low !== null) { chartIndex = i; break; }
    }
    if (chartIndex < 0 && history.length) chartIndex = history.length - 1;
    const chartBar = chartIndex >= 0 ? history[chartIndex] : null;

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
    // Cierre anterior del gráfico: el de la barra previa a la que aporta
    // el OHLC pintado (conjunto coherente y fechado), no el de una barra
    // posterior solo-cierre. Para métricas de la cotización manda la
    // barra previa a la última de la serie.
    const previousOf = (index: number) => {
        const prevBar = index > 0 ? history[index - 1] : null;
        const chartPrevious = sameScale && prevBar ? positive(prevBar.close) : null;
        return quotePreviousDated
            ? { value: quotePrevious, date: quotePreviousDate, fromQuote: true }
            : chartPrevious !== null && prevBar
                ? { value: chartPrevious, date: validDay(prevBar.date), fromQuote: false }
                : { value: null, date: null, fromQuote: false };
    };
    const previous = previousOf(history.length - 1);
    const chartPrevious = previousOf(chartIndex);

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
                previousCloseLabel: previousCloseLabelOf(previous, metricsSession ?? validDay(quote.tradingDate), quote.priceSession),
                chartLag,
            };
        }
    }

    // 2. OHLC de la última vela completa, con la misma regla de escala
    //    y su sesión declarada (puede no ser la de la última barra).
    if (chartBar && sameScale) {
        const ohlc = saneOhlc(chartBar.open, chartBar.high, chartBar.low);
        if (ohlc.open !== null || ohlc.high !== null || ohlc.low !== null) {
            return {
                ...ohlc,
                previousClose: chartPrevious.value,
                source: 'chart',
                sessionDate: validDay(chartBar.date),
                previousDate: chartPrevious.date,
                previousFromQuote: chartPrevious.fromQuote,
                previousCloseLabel: previousCloseLabelOf(chartPrevious, validDay(chartBar.date), quote?.priceSession),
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
        previousCloseLabel: previousCloseLabelOf(previous, null, quote?.priceSession),
        chartLag,
    };
}
