import { researchRequest } from '@/lib/research/client';

/**
 * Variación diaria única: cierres datados de market_prices (backend
 * /api/market/changes, misma función que Movers). Mercado, watchlist y Movers
 * muestran el mismo % para el mismo precio porque leen la misma fuente.
 */
export type DatedChange = {
  price: number;
  currency: string;
  change: number | null;
  changePercent: number | null;
  previousClose: number | null;
  date: string | null;
  /** Fuente registrada del cierre (p. ej. 'yfinance'); null si el backend no la declara. */
  source: string | null;
  /** Hora de registro del cierre en BD (ISO); null si no consta. */
  registeredAt: string | null;
};

type ChangesResponse = {
  items?: Record<
    string,
    {
      price: number | null;
      currency: string | null;
      change: number | null;
      change_pct: number | null;
      previous_close: number | null;
      date: string | null;
      source?: string | null;
      registered_at?: string | null;
    }
  >;
};

/** Devuelve tickers con cierre datado; la variación puede venir N/D (null). */
export async function fetchDatedChanges(symbols: string[]): Promise<Record<string, DatedChange>> {
  const unique = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))];
  if (unique.length === 0) return {};
  try {
    const data = await researchRequest<ChangesResponse>(
      `/api/market/changes?tickers=${encodeURIComponent(unique.join(','))}`,
      { cache: 'no-store', fast: true },
    );
    const out: Record<string, DatedChange> = {};
    for (const [symbol, item] of Object.entries(data?.items ?? {})) {
      // Precio sin variación comparable (AMZN/GOOGL N/D en móvil 14-dic):
      // el cierre datado SÍ se publica con su fecha y la variación queda
      // N/D; tirar la fila entera convertía un precio real en «sin precio».
      if (typeof item.price !== 'number' || !Number.isFinite(item.price) || item.price <= 0) continue;
      out[symbol.toUpperCase()] = {
        price: item.price,
        currency: item.currency ?? '',
        change: typeof item.change === 'number' && Number.isFinite(item.change) ? item.change : null,
        changePercent: typeof item.change_pct === 'number' && Number.isFinite(item.change_pct) ? item.change_pct : null,
        previousClose: typeof item.previous_close === 'number' && Number.isFinite(item.previous_close) && item.previous_close > 0 ? item.previous_close : null,
        date: item.date,
        source: item.source ?? null,
        registeredAt: item.registered_at ?? null,
      };
    }
    return out;
  } catch {
    return {};
  }
}
