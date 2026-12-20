'use server';

import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';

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

export type StrategyAuditRunResult =
    | { estado: 'ok' | 'ya_calculado'; veredictos: number }
    | { estado: 'datos_pendientes'; faltan: string[] }
    | { estado: 'historia_insuficiente' }
    | { estado: 'desactivada' }
    | { estado: 'error' };

/**
 * Dispara la auditoría del Strategy Lab sobre los datos ya guardados
 * (POST /runs, idempotente por huella del panel: si este panel ya tiene
 * veredicto, el motor lo devuelve sin recalcular). El lote también
 * corre solo a diario tras las ingestas y al arrancar si falta el
 * veredicto; este disparo es para no esperar a esa corrida tras cargar
 * datos nuevos. Ni el disparo ni el lote diario dependen
 * del flag CAVAAI_ENABLE_STRATEGY_LAB (solo gatea prerregistros).
 */
export async function runStrategyAudit(): Promise<StrategyAuditRunResult> {
    try {
        const payload = await researchRequest<unknown>('/api/strategy-lab/runs', {
            method: 'POST',
            // El lote completo no cabe en el presupuesto global de 15 s;
            // sin reintento: reenviar apila una segunda corrida encima.
            timeoutMs: 55_000,
            retryOnTimeout: false,
        });
        const body = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>;
        if (body.estado === 'historia_insuficiente') return { estado: 'historia_insuficiente' };
        if (body.estado === 'datos_pendientes') {
            const faltan = Array.isArray(body.faltan)
                ? body.faltan.filter((v): v is string => typeof v === 'string')
                : [];
            return { estado: 'datos_pendientes', faltan };
        }
        const veredictos = Array.isArray(body.veredictos) ? body.veredictos.length : 0;
        if (veredictos > 0) {
            return { estado: body.estado === 'ya_calculado' ? 'ya_calculado' : 'ok', veredictos };
        }
        return { estado: 'error' };
    } catch (error) {
        if (error instanceof AppError && error.statusCode === 404) return { estado: 'desactivada' };
        return { estado: 'error' };
    }
}
