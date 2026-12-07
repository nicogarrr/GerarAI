'use server';

import { researchRequest } from '@/lib/research/client';
import type { Recommendation } from '@/lib/research/recommendations';

/** Recomendación explicada de un ticker (GET, solo lectura, sin órdenes). */
export async function getRecommendation(ticker: string): Promise<Recommendation> {
  const clean = ticker.trim().toUpperCase();
  return researchRequest<Recommendation>(`/api/recommendations/${encodeURIComponent(clean)}`, {
    cache: 'no-store',
  });
}
