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
  /** Sesión del cierre anterior comparable; null si la variación es N/D. */
  previousDate?: string | null;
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
      previous_date?: string | null;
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
      const previousClose = typeof item.previous_close === 'number' && Number.isFinite(item.previous_close) && item.previous_close > 0 ? item.previous_close : null;
      // Variación que no cuadra con precio/cierre previo (split sin ajustar,
      // unidad mezclada) o imposible (<-100 %): N/D, el cierre se conserva.
      const expected = previousClose === null ? null : item.price - previousClose;
      const change = expected !== null && typeof item.change === 'number' && Number.isFinite(item.change)
        && Math.abs(item.change - expected) <= Math.max(0.02, Math.abs(expected) * 0.02, (previousClose ?? 0) * 0.001) ? item.change : null;
      const expectedPct = expected === null || previousClose === null ? null : (expected / previousClose) * 100;
      const changePercent = expectedPct !== null && typeof item.change_pct === 'number' && Number.isFinite(item.change_pct)
        && item.change_pct >= -100 && Math.abs(item.change_pct - expectedPct) <= Math.max(0.05, Math.abs(expectedPct) * 0.02) ? item.change_pct : null;
      // Fecha imposible o futura (+1 día de margen de huso): cierre sin
      // fecha atribuida; selectDatedClose no lo dejará ganar a uno fechado.
      const date = typeof item.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item.date)
        && item.date <= new Date(Date.now() + 86_400_000).toISOString().slice(0, 10) ? item.date : null;
      // La sesión contra la que se compara viaja con la variación: sin ella
      // un % contra un cierre de hace una semana se lee como variación de
      // la última sesión. Solo se declara si la variación se publica.
      const previousDate = changePercent !== null && typeof item.previous_date === 'string'
        && /^\d{4}-\d{2}-\d{2}$/.test(item.previous_date)
        && (date === null || item.previous_date < date) ? item.previous_date : null;
      out[symbol.toUpperCase()] = {
        price: item.price,
        currency: item.currency ?? '',
        change,
        changePercent,
        previousClose,
        date,
        previousDate,
        source: item.source ?? null,
        registeredAt: item.registered_at ?? null,
      };
    }
    return out;
  } catch {
    return {};
  }
}
