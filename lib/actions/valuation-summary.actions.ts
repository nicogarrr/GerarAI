'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import { researchRequest } from '@/lib/research/client';
import type { ValuationSummary } from '@/lib/research/valuation-summary';

/** Resúmenes de instantáneas persistidas: 5 min de caché de servidor por
 *  usuario y lote. Sin ella cada visita al screener/watchlist/cartera
 *  repetía la consulta pesada del lote entero (y el reintento por timeout
 *  la duplicaba: el backend no cancela el intento abortado). El margen se
 *  calcula en el cliente con la cotización fresca, así que la caché no
 *  congela ningún precio. */
const VALUATION_SUMMARIES_CACHE_TTL_SECONDS = 300;

export async function getValuationSummaries(symbols: string[]): Promise<Record<string, ValuationSummary>> {
  const user = await requireAuthenticatedUser();
  const wanted = [...new Set(symbols.map(s => s.trim().toUpperCase()).filter(Boolean))].sort().slice(0, 60);
  if (!wanted.length) return {};
  return cachedFetch(
    `valuation-summaries:${user.id}:${wanted.join(',')}`,
    async () => {
      const data = await researchRequest<{ items: Record<string, ValuationSummary> }>(
        `/api/valuation/summary?tickers=${encodeURIComponent(wanted.join(','))}`,
        // Presupuesto algo menor que el del cliente (15 s) y sin reintento
        // automático: reintentar apila un segundo lote completo sobre el
        // primero justo cuando el motor va lento (amplificador A11).
        { cache: 'no-store', timeoutMs: 14_000, retryOnTimeout: false },
      );
      return data.items;
    },
    VALUATION_SUMMARIES_CACHE_TTL_SECONDS,
  );
}
