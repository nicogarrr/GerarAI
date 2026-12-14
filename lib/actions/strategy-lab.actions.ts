'use server';

import { researchRequest } from '@/lib/research/client';

/** Veredictos persistidos del Strategy Lab (sólo lectura, filtrados por inquilino en el motor). */
export async function getStrategyVerdicts(limit = 20): Promise<unknown> {
    return researchRequest<unknown>(`/api/strategy-lab/verdicts?limit=${Math.max(1, Math.min(100, Math.trunc(limit)))}`);
}

/** Patrones de comportamiento del inversor (solo lectura, tenant autenticado). */
export async function getBehaviorPatterns(): Promise<unknown> {
    return researchRequest<unknown>('/api/behavior/patterns');
}

/** Seguimiento simuladas vs reales; las filas demo llegan declaradas por Next. */
export async function getSimVsReal(demoRows: unknown[]): Promise<unknown> {
    return researchRequest<unknown>('/api/behavior/sim-vs-real', {
        method: 'POST',
        body: JSON.stringify({ demo_rows: demoRows.slice(0, 500) }),
    });
}
