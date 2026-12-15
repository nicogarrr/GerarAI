'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import type {
  Recommendation,
  RecommendationHistory,
  RecommendationsBatchResponse,
} from '@/lib/research/recommendations';

/** Tope sin reintento: sin él cada lectura pagaba el presupuesto global
 * (15 s + reintento) y la pantalla se quedaba ~15 s en esqueleto aunque
 * hubiera copia guardada fechada esperando. */
const RECOMMENDATIONS_READ_TIMEOUT_MS = 8_000;

/** Recomendación explicada de un ticker (GET, solo lectura, sin órdenes). */
export async function getRecommendation(ticker: string): Promise<Recommendation> {
  const clean = ticker.trim().toUpperCase();
  return researchRequest<Recommendation>(`/api/recommendations/${encodeURIComponent(clean)}`, {
    cache: 'no-store', timeoutMs: RECOMMENDATIONS_READ_TIMEOUT_MS, retryOnTimeout: false,
  });
}

export interface RecommendationsRankingResult {
  items: Record<string, Recommendation>;
  /** Tickers pedidos que el backend no devolvió (empresa desconocida): no es un error. */
  missing: string[];
  /** true si el motor no respondió: nunca se inventa un ranking vacío como «no tienes nada». */
  unavailable: boolean;
  /** Frío: el motor calcula en fondo; items puede ser un parcial útil. */
  pending: boolean;
  partial: boolean;
  /** Copia fechada del motor en refresco (as_of manda, no «ahora»). */
  stale: boolean;
  asOf: string | null;
  computed: number;
  total: number;
}

/**
 * Recomendaciones por lotes de la cartera + la watchlist (GET, solo lectura).
 * La API por lotes ya existía (`GET /api/recommendations?tickers=A,B`, máx.
 * 60); esta acción es el cableado que le faltaba a la vista de ranking:
 * antes `getRecommendation` no tenía ningún llamador.
 */
export async function getRecommendations(tickers: string[]): Promise<RecommendationsRankingResult> {
  const wanted = [...new Set(tickers.map((t) => t.trim().toUpperCase()).filter(Boolean))].slice(0, 60);
  if (wanted.length === 0) {
    return {
      items: {}, missing: [], unavailable: false,
      pending: false, partial: false, stale: false, asOf: null,
      computed: 0, total: 0,
    };
  }
  try {
    await requireAuthenticatedUser();
    const data = await researchRequest<RecommendationsBatchResponse>(
      `/api/recommendations?tickers=${encodeURIComponent(wanted.join(','))}`,
      { cache: 'no-store', timeoutMs: RECOMMENDATIONS_READ_TIMEOUT_MS, retryOnTimeout: false },
    );
    const rawItems = data?.items && typeof data.items === 'object' ? data.items : {};
    // Solo lo pedido, una vez por empresa: claves en otra capitalización
    // cuentan como devueltas (no como missing a la vez), duplicados de la
    // misma compañía y tickers no pedidos no inflan conteos ni ranking.
    const wantedSet = new Set(wanted);
    const items: Record<string, Recommendation> = {};
    for (const rec of Object.values(rawItems)) {
      const ticker = typeof rec?.ticker === 'string' ? rec.ticker.trim().toUpperCase() : '';
      if (!ticker || !wantedSet.has(ticker) || ticker in items) continue;
      items[ticker] = { ...rec, ticker };
    }
    return {
      items,
      missing: wanted.filter((t) => !(t in items)),
      unavailable: data?.unavailable === true,
      pending: data?.pending === true,
      partial: data?.partial === true,
      stale: data?.stale === true,
      asOf: typeof data?.as_of === 'string' ? data.as_of : null,
      computed: typeof data?.computed === 'number' ? data.computed : Object.keys(items).length,
      total: typeof data?.total === 'number' ? data.total : wanted.length,
    };
  } catch (error) {
    console.error('getRecommendations error:', error);
    return {
      items: {}, missing: wanted, unavailable: true,
      pending: false, partial: false, stale: false, asOf: null,
      computed: 0, total: wanted.length,
    };
  }
}

/**
 * Precalienta el lote del universo (cartera + watchlist) sin bloquear:
 * en frío el motor responde `pending` al instante y calcula en fondo
 * por trozos, así que al abrir /recomendaciones el ranking ya está
 * caliente o con un parcial útil. Se llama desde Inicio tras responder
 * (after()), nunca en el camino de pintado.
 */
export async function warmRecommendations(tickers: string[]): Promise<void> {
  await getRecommendations(tickers).catch(() => undefined);
}

export interface RecommendationsHistoryResult {
  history: RecommendationHistory | null;
  /** true si el motor no respondió: se declara, no se finge «sin datos». */
  unavailable: boolean;
}

/**
 * Validación histórica (GET /api/recommendations/history): el agregado ya
 * existía en el backend y en el Cerebro, pero ninguna pantalla lo leía, así
 * que el IC95 de Wilson y la muestra honesta de P7 no llegaban al usuario.
 */
export async function getRecommendationsHistory(): Promise<RecommendationsHistoryResult> {
  try {
    await requireAuthenticatedUser();
    const history = await researchRequest<RecommendationHistory>(
      '/api/recommendations/history',
      { cache: 'no-store', timeoutMs: RECOMMENDATIONS_READ_TIMEOUT_MS, retryOnTimeout: false },
    );
    return { history: history ?? null, unavailable: !history };
  } catch (error) {
    console.error('getRecommendationsHistory error:', error);
    return { history: null, unavailable: true };
  }
}
