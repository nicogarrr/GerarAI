import type { PrivateViewScope } from '@/lib/auth/private-view-cache';
import { isContributionSplit, type ContributionSplit } from '@/lib/plan/contribution-split';

/**
 * Copia guardada de /plan (plan, aportaciones, desviación y reparto del
 * mes) para cuando el motor no responde. La copia volátil va por usuario (una cuenta no ve
 * el plan de otra en este navegador), el dato lleva su fecha (fetchedAt)
 * y una entrada corrupta o con otra forma se descarta entera: sin copia
 * válida no hay vista guardada, solo el error honesto.
 *
 * Solo se guarda el último dato BUENO (las props frescas del servidor).
 * Un fallo nunca lo pisa: ver components/plan/PlanView.tsx.
 *
 * Los registros son Record<string, unknown> (el mismo DataRecord que
 * pintan RecordDetail/RecordList): la vista guardada los pinta tal cual
 * llegaron, sin inventar cifras ni sustituir N/D por cero.
 */
export type CachedPlan = {
    plan: Record<string, unknown> | null;
    contributions: Record<string, unknown>[];
    drift: Record<string, unknown> | null;
    split: ContributionSplit | null;
    currencyContractEnabled: boolean;
    fetchedAt: string;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);

function isCachedPlan(value: unknown): value is CachedPlan {
    if (!isRecord(value)) return false;
    if (!(value.plan === null || isRecord(value.plan))) return false;
    if (!Array.isArray(value.contributions) || !value.contributions.every(isRecord)) return false;
    if (!(value.drift === null || isRecord(value.drift))) return false;
    if (!(value.split === null || isContributionSplit(value.split))) return false;
    if (typeof value.currencyContractEnabled !== 'boolean') return false;
    if (typeof value.fetchedAt !== 'string' || !Number.isFinite(Date.parse(value.fetchedAt))) return false;
    return true;
}

export function readCachedPlan(scope: PrivateViewScope | null, userId: string): CachedPlan | null {
    const value = scope?.read('plan', userId);
    return isCachedPlan(value) ? value : null;
}

export function writeCachedPlan(scope: PrivateViewScope | null, userId: string, entry: CachedPlan): void {
    if (isCachedPlan(entry)) scope?.write('plan', userId, entry);
}
