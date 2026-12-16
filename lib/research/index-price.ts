import type { DatedChange } from '@/lib/market/dated-change';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

/**
 * Precio de la tarjeta del índice /research: misma frescura que Explorar y
 * Mercados. El cierre oficial datado (viernes) no puede ser la única cifra
 * un lunes con sesión en curso mientras el resto de pantallas muestra el
 * precio del día: si la cotización extendida es de una sesión posterior al
 * cierre datado, manda ella (con su fecha); si es de la misma sesión o
 * anterior, manda el cierre oficial. Divisa distinta = unidad ambigua
 * (GBp frente a GBP): no se mezcla, se conserva el cierre.
 */
export function fresherIndexPrice(
    dated: DatedChange | undefined,
    quote: ExtendedQuote | null | undefined,
): DatedChange | undefined {
    if (!quote || quote.status === 'unavailable') return dated;
    const price = quote.price;
    const day = quote.trading_date;
    if (typeof price !== 'number' || !Number.isFinite(price) || price <= 0) return dated;
    if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return dated;
    if (dated?.date && day <= dated.date) return dated;
    const currency = typeof quote.currency === 'string' ? quote.currency.trim() : '';
    if (!currency) return dated;
    if (dated?.currency && dated.currency !== currency) return dated;
    const prev = quote.previous_close;
    const prevDay = quote.previous_close_date;
    const comparable =
        typeof prev === 'number' && Number.isFinite(prev) && prev > 0 &&
        typeof prevDay === 'string' && prevDay < day;
    return {
        price,
        currency,
        change: comparable ? price - prev : null,
        changePercent: comparable ? ((price - prev) / prev) * 100 : null,
        previousClose: comparable ? prev : null,
        date: day,
        previousDate: comparable ? prevDay : null,
        source: typeof quote.source === 'string' ? quote.source : null,
        registeredAt: null,
    };
}

/** Aplica `fresherIndexPrice` a todo el lote visible del índice. */
export function mergeIndexPrices(
    dated: Record<string, DatedChange>,
    quotes: Record<string, ExtendedQuote | null>,
): Record<string, DatedChange> {
    const out: Record<string, DatedChange> = { ...dated };
    for (const [symbol, quote] of Object.entries(quotes)) {
        const key = symbol.trim().toUpperCase();
        const merged = fresherIndexPrice(out[key], quote);
        if (merged) out[key] = merged;
    }
    return out;
}
