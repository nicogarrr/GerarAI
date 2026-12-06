/**
 * Regla de un solo precio en el panel de analistas.
 *
 * El backend calcula `upside_percent` contra su `reference_price` (el precio
 * al obtener los datos), que puede diferir de la cotización de la cabecera
 * (ASTS: 30,82 frente a 31,29). Cuando la ficha dispone de la cotización de la
 * cabecera, en la misma unidad que los objetivos, el potencial se recalcula
 * contra ESA cotización y el pie dice cuál es. Sin cotización válida se
 * conserva el potencial del backend con su precio de referencia. Nunca se
 * inventa un precio, un 0 ni un NaN.
 */
import { sameTargetUnit, convertWithPortfolioFx } from '@/lib/analyst-target-currency';
import { isValidCurrencyCode } from '@/lib/format';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

export type AnalystPriceBasis = 'header' | 'reference';
export type AnalystPrice = { price: number; basis: AnalystPriceBasis };

/** Precio de la cabecera usable: finito, > 0, con divisa válida y sin estado «no disponible». */
export function headerPriceOf(quote: ExtendedQuote | null | undefined): { price: number; currency: string } | null {
    if (!quote || quote.status === 'unavailable') return null;
    const price = quote.price;
    if (price === null || price === undefined || !Number.isFinite(price) || price <= 0) return null;
    const currency = quote.currency;
    if (!isValidCurrencyCode(currency)) return null;
    return { price, currency: currency as string };
}

/**
 * Precio contra el que se calcula el potencial, en la unidad de los objetivos
 * (`targetCurrency`). Cabecera si es utilizable y convertible sin tipos de
 * cambio (misma divisa; peniques/libras se ajustan exacto); si no, el
 * `reference_price` del backend; si tampoco, null.
 */
export function analystPrice(
    targetCurrency: string | null | undefined,
    referencePrice: number | null | undefined,
    quote: ExtendedQuote | null | undefined,
): AnalystPrice | null {
    const header = targetCurrency ? headerPriceOf(quote) : null;
    if (header && targetCurrency) {
        const price = sameTargetUnit(header.currency, targetCurrency)
            ? header.price
            : convertWithPortfolioFx(header.price, header.currency, targetCurrency, null, null);
        if (price !== null && Number.isFinite(price) && price > 0) return { price, basis: 'header' };
    }
    if (referencePrice !== null && referencePrice !== undefined && Number.isFinite(referencePrice) && referencePrice > 0) {
        return { price: referencePrice, basis: 'reference' };
    }
    return null;
}

/**
 * Potencial (%) de un objetivo. Con precio de cabecera se recalcula (1 decimal,
 * como el backend); con el de referencia se usa el del backend tal cual.
 */
export function analystUpside(
    target: number | null | undefined,
    backendUpside: number | null | undefined,
    price: AnalystPrice | null,
): number | null {
    if (price?.basis === 'header') {
        if (target === null || target === undefined || !Number.isFinite(target)) return null;
        return Math.round((target / price.price - 1) * 1000) / 10;
    }
    return backendUpside === null || backendUpside === undefined || !Number.isFinite(backendUpside) ? null : backendUpside;
}
