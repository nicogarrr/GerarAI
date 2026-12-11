'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import type { Recommendation, RecommendationsBatchResponse } from '@/lib/research/recommendations';

/** Recomendación explicada de un ticker (GET, solo lectura, sin órdenes). */
export async function getRecommendation(ticker: string): Promise<Recommendation> {
  const clean = ticker.trim().toUpperCase();
  return researchRequest<Recommendation>(`/api/recommendations/${encodeURIComponent(clean)}`, {
    cache: 'no-store',
  });
}

export interface RecommendationsRankingResult {
  items: Record<string, Recommendation>;
  /** Tickers pedidos que el backend no devolvió (empresa desconocida): no es un error. */
  missing: string[];
  /** true si el motor no respondió: nunca se inventa un ranking vacío como «no tienes nada». */
  unavailable: boolean;
}

/**
 * Recomendaciones por lotes de la cartera + la watchlist (GET, solo lectura).
 * La API por lotes ya existía (`GET /api/recommendations?tickers=A,B`, máx.
 * 60); esta acción es el cableado que le faltaba a la vista de ranking:
 * antes `getRecommendation` no tenía ningún llamador.
 */
export async function getRecommendations(tickers: string[]): Promise<RecommendationsRankingResult> {
  const wanted = [...new Set(tickers.map((t) => t.trim().toUpperCase()).filter(Boolean))].slice(0, 60);
  if (wanted.length === 0) return { items: {}, missing: [], unavailable: false };
  try {
    await requireAuthenticatedUser();
    const data = await researchRequest<RecommendationsBatchResponse>(
      `/api/recommendations?tickers=${encodeURIComponent(wanted.join(','))}`,
      { cache: 'no-store' },
    );
    const items = data?.items && typeof data.items === 'object' ? data.items : {};
    return { items, missing: wanted.filter((t) => !(t in items)), unavailable: false };
  } catch (error) {
    console.error('getRecommendations error:', error);
    return { items: {}, missing: wanted, unavailable: true };
  }
}
