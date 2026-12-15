'use server';

import { researchRequest } from '@/lib/research/client';
import type { MarketThemes } from '@/lib/market/themes';

/**
 * Temas de mercado (cestas curadas, media simple, YTD y 1M).
 *
 * Sin catch a propósito: si el servidor no responde, la página muestra el estado
 * "desconectado" en vez de un ranking vacío que parezca un dato. El backend ya cachea
 * una hora y la ruta es no bloqueante (get_background: en frío devuelve
 * refreshing=true al instante), así que 60 s solo alargaba el esqueleto ante
 * un backend colgado; 15 s sin reintento de timeout acota la espera visible.
 */
export async function getMarketThemes(): Promise<MarketThemes> {
  const payload = await researchRequest<MarketThemes>('/api/market/themes', { timeoutMs: 15_000, retryOnTimeout: false });
  if (!payload || !Array.isArray(payload.themes)) {
    throw new Error('Respuesta de temas de mercado no válida.');
  }
  return payload;
}

