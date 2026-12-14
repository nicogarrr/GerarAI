'use server';

import { researchRequest } from '@/lib/research/client';

/**
 * Detalle de salud de fuentes (P11). La identidad firmada de researchRequest
 * desbloquea el detalle de GET /api/data-sources (vendors, frenos 429); el
 * carril anónimo solo devuelve el estado agregado y nunca se usa aquí.
 */
export async function getDataSourcesHealth(): Promise<unknown> {
    return researchRequest<unknown>('/api/data-sources');
}
