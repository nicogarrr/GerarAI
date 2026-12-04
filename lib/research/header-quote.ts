import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { quoteSymbolFor } from '@/lib/market/quote-symbol';

/**
 * Cotizacion de la cabecera derivada del market SIN bloquear el primer arbol:
 * en cuanto el market da el listado se pide la cotizacion (`read`), en paralelo
 * al resto de lecturas. Nunca rechaza: sin market, sin simbolo o con fallo de
 * `read` => null (el cliente la pide como antes). Nunca se fabrica un precio.
 */
export function headerQuoteFromMarket(
  market: Promise<CompanyMarketSnapshot>,
  read: (symbol: string) => Promise<ExtendedQuote | null>,
): Promise<ExtendedQuote | null> {
  return market
    .then((snapshot) => {
      const symbol = quoteSymbolFor({ exchange: snapshot.exchange ?? undefined, currency: snapshot.currency ?? undefined }, snapshot.ticker);
      return symbol ? read(symbol) : null;
    })
    .catch(() => null);
}

/** Fecha de la cotizacion del market para el aviso de listado; null si falla o no hay. Nunca rechaza. */
export function priceAsOfFromMarket(market: Promise<CompanyMarketSnapshot>): Promise<string | null> {
  return market.then((snapshot) => snapshot.quote?.priceAsOf ?? null).catch(() => null);
}
