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
import { isLatestSessionClose, sessionDateEt } from '@/lib/market/quote-freshness';
import { plausibleUpsidePct } from '@/lib/research/valuation-summary';

export type AnalystPriceBasis = 'header' | 'reference';
export type AnalystPrice = { price: number; basis: AnalystPriceBasis };

/**
 * Precio de la cabecera usable como precio vigente: finito, > 0, con divisa
 * válida, sin estado «no disponible» y de la última sesión exigible. Una
 * cotización fechada días atrás (p. ej. el 20-nov servida el 14-dic) no es
 * el precio de hoy: no alimenta margen, rango 52s «hoy» ni potencial de
 * analistas como si lo fuera. Sin fecha declarada se conserva el
 * comportamiento anterior (la cabecera ya la rotula con su hora).
 */
export function headerPriceOf(
    quote: ExtendedQuote | null | undefined,
    nowMs: number = Date.now(),
): { price: number; currency: string } | null {
    if (!quote || quote.status === 'unavailable') return null;
    const sessionDate = typeof quote.trading_date === 'string' && quote.trading_date
        ? quote.trading_date
        : typeof quote.timestamp === 'number' && Number.isFinite(quote.timestamp) && quote.timestamp > 0
            ? sessionDateEt(quote.timestamp)
            : null;
    if (sessionDate !== null && !isLatestSessionClose(sessionDate, nowMs)) return null;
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
 * Potencial (%) de un objetivo contra el precio declarado (cabecera o
 * referencia), recalculado siempre con 1 decimal: la media del consenso no
 * trae potencial del backend y antes la ficha no lo ensenaba mientras las
 * listas si, con otra base. Sin precio declarado se usa el del backend.
 * En ambos casos manda la banda 0,2x-5x (plausibleUpsidePct, la misma del
 * consenso): un objetivo 12x/0,1x el precio no deriva un +1.100 %/-90 %.
 */
export function analystUpside(
    target: number | null | undefined,
    backendUpside: number | null | undefined,
    price: AnalystPrice | null,
): number | null {
    if (price) {
        if (target === null || target === undefined || !Number.isFinite(target) || target <= 0) return null;
        if (!Number.isFinite(price.price) || price.price <= 0) return null;
        // Banda sobre el % crudo: 400,04 % no entra redondeado a 400,0 %.
        const raw = (target / price.price - 1) * 100;
        return plausibleUpsidePct(raw) === null ? null : Math.round(raw * 10) / 10;
    }
    return plausibleUpsidePct(backendUpside);
}
