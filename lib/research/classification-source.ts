import type { ResearchIndexSort } from '@/lib/research/index-filter';

/**
 * De dónde sale la clasificación de «valorables» del índice /research.
 *
 * `lean` (GET /api/companies/snapshots/lean) trae solo tesis, valoración y
 * modelo: basta para el contador/filtro «valorables» y para los órdenes por
 * margen o valoración. NO trae research_health (depende de 8 conteos), así que
 * el orden por cobertura y las tarjetas necesitan el snapshot completo.
 */
export type ClassificationMode = 'lean' | 'full';

export function classificationMode(sort: ResearchIndexSort): ClassificationMode {
    return sort === 'coverage' ? 'full' : 'lean';
}

/**
 * ¿Hay que pedir el snapshot COMPLETO de un ticker visible? Con clasificación
 * completa se reutiliza el ya leído; con lean nunca (falta research_health).
 * Un ticker sin tesis conocida no necesita snapshot (su motivo es «sin tesis»).
 */
export function visibleNeedsFullSnapshot(args: {
    mode: ClassificationMode;
    unreadable: boolean;
    classified: boolean;
    hasThesis: boolean | null;
}): boolean {
    if (args.unreadable) return true;
    if (args.mode === 'full' && args.classified) return false;
    return args.hasThesis === null || args.hasThesis;
}

/** Clave de caché por usuario y modo: lean y completo nunca se mezclan. */
export function classificationCacheScope(userId: string | number, mode: ClassificationMode): string {
    return `${userId}:${mode}`;
}
