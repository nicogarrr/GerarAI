/**
 * Reconciliación precio de cabecera ↔ gráfico de la ficha.
 *
 * Auditoría cero-bugs 2026-12-17 (ASTS/BRK.B, y vale para cualquier
 * ticker): la cabecera sondea la cotización extendida cada ~60 s
 * (premercado/regular/post-cierre, con su hora y su fuente), mientras el
 * gráfico pintaba la serie diaria del snapshot SSR —caché de velas de
 * hasta ~15 min y otra fuente posible (Finnhub frente a Yahoo)— con su
 * último cierre en grande y solo «Diario · fecha · serie» en pequeño.
 * Dos cifras distintas en la misma pantalla sin declarar sesión, hora
 * ni fuente de cada una: parecían el mismo dato con dos valores.
 *
 * Regla única, general (sin parches por ticker):
 * 1. Sesión regular (o último precio regular con el mercado cerrado):
 *    la cotización de cabecera ES el último punto de la serie diaria.
 *    Si la última vela es de esa sesión se actualiza su cierre (y sus
 *    extremos solo con métricas fechadas de la misma sesión); si la
 *    serie va por detrás se añade la vela de la sesión con ese cierre,
 *    sin inventar OHLC que la cotización no fecha. Cabecera y gráfico
 *    enseñan así la misma cifra, con la etiqueta de sesión y la hora
 *    de la cotización y ambas fuentes declaradas si difieren.
 * 2. Premercado/post-cierre/nocturna: ese precio NO es el cierre diario
 *    y no pisa la vela regular. La serie queda intacta y el gráfico
 *    declara las dos cifras con su sesión: último cierre diario con su
 *    fecha/fuente y el precio extendido de cabecera con su hora/fuente.
 * 3. Cotización inválida, de otra divisa/escala o más vieja que la
 *    serie: no se toca nada (nunca se retrocede la serie ni se mezcla
 *    una escala x100 de subunidad sin convertirla antes).
 *
 * Módulo puro: sin red ni formato, para probarlo con vitest/node.
 */
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { chartPriceUnit } from './chart-price-units.ts';

export type HeaderChartBar = {
    date: string;
    open?: number | null;
    high?: number | null;
    low?: number | null;
    close: number;
    volume?: number | null;
};

export type HeaderChartQuote = {
    price?: number | null;
    currency?: string | null;
    source?: string | null;
    /** Instante del precio (epoch en segundos). */
    timestamp?: number | null;
    /** Día de negociación del precio (YYYY-MM-DD). */
    tradingDate?: string | null;
    /** Sesión del precio: 'pre' | 'regular' | 'post' | 'overnight' | … */
    priceSession?: string | null;
    open?: number | null;
    high?: number | null;
    low?: number | null;
    /** Sesión de las métricas OHLC tal como la declara el backend. */
    metricsSession?: string | null;
};

export type HeaderChartReconciliation<T extends HeaderChartBar> = {
    bars: T[];
    /**
     * 'synced': el último punto ya es el precio de cabecera (regular).
     * 'extended': pre/post/nocturna declarado aparte, serie intacta.
     * 'none': sin cotización utilizable o más vieja que la serie.
     */
    mode: 'synced' | 'extended' | 'none';
    /** Precio de cabecera en la unidad mayor del gráfico; null si no vale. */
    headerPrice: number | null;
};

function positive(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null;
}

function validDay(value: unknown): string | null {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const parsed = new Date(`${value}T12:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : null;
}

function validEpoch(value: unknown): boolean {
    return positive(value) !== null && Number.isSafeInteger(value)
        && Number.isFinite(new Date((value as number) * 1000).getTime());
}

/** Precio de cabecera válido convertido a la unidad mayor del gráfico. */
export function headerPriceInChartUnit(
    quote: HeaderChartQuote | null | undefined,
    chartCurrency: string | null | undefined,
): number | null {
    if (!quote) return null;
    const rawPrice = positive(quote.price);
    if (rawPrice === null || !validDay(quote.tradingDate) || !validEpoch(quote.timestamp)) return null;
    if (!['regular', 'pre', 'post', 'overnight'].includes(quote.priceSession ?? '')) return null;
    const quoteUnit = chartPriceUnit(quote.currency);
    const chartUnit = chartPriceUnit(chartCurrency);
    if (!quoteUnit || !chartUnit || quoteUnit.currency !== chartUnit.currency) return null;
    return rawPrice / quoteUnit.divisor;
}

export function reconcileChartWithHeader<T extends HeaderChartBar>(
    bars: readonly T[],
    quote: HeaderChartQuote | null | undefined,
    chartCurrency: string | null | undefined,
): HeaderChartReconciliation<T> {
    const unchanged = [...bars];
    const none: HeaderChartReconciliation<T> = { bars: unchanged, mode: 'none', headerPrice: null };
    if (!quote || !bars.length) return none;
    const rawPrice = positive(quote.price);
    const tradingDate = validDay(quote.tradingDate);
    if (rawPrice === null || !tradingDate || !validEpoch(quote.timestamp)) return none;
    // Misma escala probada: la cotización puede venir en subunidad
    // (GBX/ZAC/ILA) y el gráfico ya pinta la unidad mayor (GBP/ZAR/ILS);
    // se convierte con el divisor declarado, nunca por magnitud.
    const quoteUnit = chartPriceUnit(quote.currency);
    const chartUnit = chartPriceUnit(chartCurrency);
    if (!quoteUnit || !chartUnit || quoteUnit.currency !== chartUnit.currency) return none;
    const price = rawPrice / quoteUnit.divisor;
    const last = bars[bars.length - 1];
    const lastDate = validDay(last.date);
    if (!lastDate || lastDate > tradingDate) return none;

    if (quote.priceSession !== 'regular') {
        // Pre/post/nocturna (o sesión desconocida): jamás pisa el cierre
        // diario; se declara aparte con su sesión y su hora.
        return quote.priceSession === 'pre' || quote.priceSession === 'post' || quote.priceSession === 'overnight'
            ? { bars: unchanged, mode: 'extended', headerPrice: price }
            : none;
    }

    // OHLC de la cotización solo si viene fechado en esta misma sesión.
    const dated = validDay(quote.metricsSession) === tradingDate;
    const metric = (value: unknown) => {
        const amount = dated ? positive(value) : null;
        return amount === null ? null : amount / quoteUnit.divisor;
    };
    const quoteOpen = metric(quote.open);
    const quoteHigh = metric(quote.high);
    const quoteLow = metric(quote.low);

    if (lastDate === tradingDate) {
        const open = positive(last.open) ?? quoteOpen;
        // La apertura es un precio negociado de la sesión: el extremo real
        // es al menos ese precio. Sin incluirla, una apertura fuera del
        // [low, high] servido dejaba la vela incoherente (hasOHLC falso),
        // las velas de todo el tramo caían a línea y la tira OHLC salía N/D.
        const highCandidates = [positive(last.high), quoteHigh, price, open].filter((v): v is number => v !== null);
        const lowCandidates = [positive(last.low), quoteLow, price, open].filter((v): v is number => v !== null);
        const synced = {
            ...last,
            close: price,
            open,
            high: highCandidates.length ? Math.max(...highCandidates) : null,
            low: lowCandidates.length ? Math.min(...lowCandidates) : null,
        };
        return { bars: [...bars.slice(0, -1), synced], mode: 'synced', headerPrice: price };
    }

    // La serie va por detrás de la sesión regular de cabecera: se añade
    // su vela con el cierre de cabecera. Sin métricas fechadas no se
    // inventa OHLC (la línea pinta el punto; las velas lo omiten).
    const appended = {
        date: tradingDate,
        open: quoteOpen,
        // Igual que al actualizar: apertura y cierre fechados acotan los
        // extremos aunque falte high o low; sin ninguna métrica fechada
        // quedan null (no se inventa OHLC).
        high: quoteHigh === null && quoteOpen === null ? null : Math.max(quoteHigh ?? price, quoteOpen ?? price, price),
        low: quoteLow === null && quoteOpen === null ? null : Math.min(quoteLow ?? price, quoteOpen ?? price, price),
        close: price,
        volume: null,
    } as T;
    return { bars: [...unchanged, appended], mode: 'synced', headerPrice: price };
}

/** ¿La cifra de cabecera difiere de la pintada a precisión visible? */
export function headerPriceDiffers(headerPrice: number | null, chartClose: number | null | undefined): boolean {
    if (headerPrice === null || typeof chartClose !== 'number' || !Number.isFinite(chartClose)) return false;
    return Math.abs(headerPrice - chartClose) > 0.005;
}
