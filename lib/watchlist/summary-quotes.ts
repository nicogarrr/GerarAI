/**
 * Cotizaciones para las tarjetas de valoración de la watchlist.
 *
 * Una sola fuente para fila y tarjeta: el monitor. Antes, si el monitor no
 * traía el símbolo (lectura parcial/caída) o la entrada había fallado
 * (`monitorSkipped`, la fila pinta N/D sin consultar el monitor), la tarjeta
 * recibía `fairValue: undefined` y caía a la lectura independiente de
 * /api/valuation-summaries: la tabla decía N/D y la tarjeta enseñaba una
 * cifra (o al revés). Aquí el override va SIEMPRE, también sin valor: un
 * N/D de la fila es un N/D de la tarjeta, con el mismo motivo.
 */
import type { Locale } from '@/lib/i18n/locale';
import { sessionDateEt } from '@/lib/market/quote-freshness';
import { fairValueReading, type ValuationMonitorLike } from './list-overview';

export type WatchlistSummaryStock = {
    symbol: string;
    price: number | null;
    currency: string | null;
    /** Sesión del precio de la fila, para fecharlo igual en la tarjeta. */
    priceAsOf?: string | null;
    priceTimestamp?: number | null;
    /** La entrada falló: la fila no consulta el monitor (N/D); la tarjeta tampoco. */
    monitorSkipped?: boolean;
};

export type WatchlistSummaryQuote = {
    symbol: string;
    price: number | null;
    currency: string | null;
    priceAsOf: string | null;
    fairValue: {
        value: number | null;
        publishable: boolean;
        stale: boolean;
        currency: string | null;
        label: string;
        asOf: string | null;
        reason: string | null;
        source: 'tesis' | 'motor' | 'motor_orientativo' | null;
        /** Valor/precio ya resuelto (fila/backend): sin él la tarjeta
            reconstruía la lectura sin precio comparable y un extremo
            publicable salía sin banda ni capado, y uno no publicable
            podía escapar de la cuarentena. */
        ratio?: number | null;
    };
};

export function watchlistSummaryQuotes(
    stocks: readonly WatchlistSummaryStock[],
    data: { items: Record<string, ValuationMonitorLike>; unavailable?: boolean },
    unavailableReason?: string | null,
    locale: Locale = 'es',
): WatchlistSummaryQuote[] {
    return stocks.map((stock) => {
        const monitor = stock.monitorSkipped
            ? null
            : data.items[stock.symbol.trim().toUpperCase()] ?? null;
        const reading = fairValueReading(monitor, stock.price, stock.currency, locale);
        return {
            symbol: stock.symbol,
            price: stock.price,
            currency: stock.currency,
            priceAsOf: stock.priceAsOf
                ?? (stock.priceTimestamp ? sessionDateEt(stock.priceTimestamp) : null),
            fairValue: {
                value: reading.value,
                publishable: reading.kind === 'publishable',
                stale: reading.stale,
                currency: reading.currency,
                label: reading.label ?? '',
                asOf: reading.asOf,
                // Mismo motivo que la celda N/D de la fila: monitor caído
                // sin último bueno se declara no disponible, no «sin datos».
                reason: reading.reason ?? (data.unavailable && !monitor ? unavailableReason ?? null : null),
                source: reading.source,
                ratio: reading.ratio,
            },
        };
    });
}
