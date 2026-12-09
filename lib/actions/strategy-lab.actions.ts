'use server';

import { researchRequest } from '@/lib/research/client';

/** Veredictos persistidos del Strategy Lab (sólo lectura, filtrados por inquilino en el motor). */
export async function getStrategyVerdicts(limit = 20): Promise<unknown> {
    return researchRequest<unknown>(`/api/strategy-lab/verdicts?limit=${Math.max(1, Math.min(100, Math.trunc(limit)))}`);
}
