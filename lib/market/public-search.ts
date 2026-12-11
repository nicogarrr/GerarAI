/**
 * Búsqueda pública de empresas (sin sesión) para la landing.
 *
 * Misma cadena de fuentes que la búsqueda autenticada
 * (`searchStocksWithStatus` en lib/actions/finnhub.actions.ts) menos el
 * master del backend, que exige identidad de tenant y por tanto no puede
 * servir a un visitante anónimo: Finnhub `/search` (vía el cliente público
 * de lib/upstream/finnhub-public.ts), listados españoles locales (sin cuota
 * ni red) y, si todo lo demás viene vacío, el registro oficial de la SEC.
 * Nunca se inventa un resultado: sin fuentes, `status: 'error'`.
 *
 * La validación de la entrada es la misma que la autenticada (≤ 120
 * caracteres, sin `<`, `>` ni controles): una consulta no admitida es un
 * resultado vacío, no un fallo del proveedor.
 */
import { searchPublicFinnhub } from '@/lib/upstream/finnhub-public';
import { mergeSpanishListings, searchSpanishListings } from '@/lib/market/spanish-search';
import { searchSecUniverse } from '@/lib/market/sec-universe-search';
import { EXCHANGE_LABEL_BY_SUFFIX } from '@/lib/market/search-coverage';
import { exactSymbolFirst, marketPriority, onePerIssuer } from '@/lib/market/search-results';
import { foldSearchQuery } from '@/lib/search-query';
import { withFetchDeadline } from '@/lib/upstream/fetch-deadline';

export type PublicCompanyResult = {
  symbol: string;
  name: string;
  exchange: string;
  currency?: string;
};

export type PublicSearchResult = {
  status: 'ok' | 'error';
  results: PublicCompanyResult[];
};

const MAX_QUERY_LENGTH = 120;
const MAX_RESULTS = 10;

/** Misma regla que `exchangeFromDisplaySymbol` (finnhub.actions.ts, no
 *  exportable desde un fichero 'use server'): sufijo de bolsa o 'US'. */
function exchangeFromDisplaySymbol(displaySymbol?: string): string {
  if (!displaySymbol) return 'US';
  const idx = displaySymbol.lastIndexOf('.');
  if (idx < 0) return 'US';
  const suffix = displaySymbol.slice(idx + 1).toUpperCase();
  return EXCHANGE_LABEL_BY_SUFFIX[suffix] ?? suffix;
}

function toPublicResults(stocks: StockWithWatchlistStatus[]): PublicCompanyResult[] {
  return stocks.slice(0, MAX_RESULTS).map((stock) => ({
    symbol: stock.symbol.toUpperCase(),
    name: stock.name,
    exchange: stock.exchange || 'US',
    ...(stock.currency ? { currency: stock.currency.toUpperCase() } : {}),
  }));
}

export async function searchPublicCompanies(query: string): Promise<PublicSearchResult> {
  if (
    typeof query !== 'string' ||
    query.length > MAX_QUERY_LENGTH ||
    /[<>\x00-\x1f]/.test(query)
  ) {
    return { status: 'ok', results: [] };
  }
  const trimmed = foldSearchQuery(query);
  if (trimmed.length < 2) return { status: 'ok', results: [] };

  const local = searchSpanishListings(query);
  try {
    const remote = await withFetchDeadline(async () => {
      if (!trimmed) return [];
      const results = await searchPublicFinnhub(trimmed);
      const ordered = marketPriority(onePerIssuer(exactSymbolFirst(results, trimmed), trimmed), trimmed);
      return ordered.map((r) => {
        const upper = (r.symbol || '').toUpperCase();
        return {
          symbol: upper,
          name: r.description || upper,
          exchange: exchangeFromDisplaySymbol(r.displaySymbol),
          type: r.type || 'Stock',
          isInWatchlist: false,
        } satisfies StockWithWatchlistStatus;
      });
    }, 4500);
    const merged = mergeSpanishListings(query, local, remote);
    if (merged.length === 0) {
      const sec = await searchSecUniverse(query);
      if (sec.length) return { status: 'ok', results: toPublicResults(sec) };
    }
    return { status: 'ok', results: toPublicResults(merged) };
  } catch (err) {
    console.error('Public stock search failed:', err);
    const fallback = mergeSpanishListings(query, local, []);
    if (fallback.length) return { status: 'ok', results: toPublicResults(fallback) };
    const sec = await searchSecUniverse(query).catch(() => []);
    if (sec.length) return { status: 'ok', results: toPublicResults(sec) };
    return { status: 'error', results: [] };
  }
}
