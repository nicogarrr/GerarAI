import type { ProPick } from '@/lib/actions/proPicks.actions';

/**
 * F184: puntuación visible de una categoría del pick. Las categorías sin
 * datos vienen marcadas en `facts` con su flag `*_neutral_sin_datos` (y la
 * deuda de bancos con `deuda_neutral_banco`): un «50» pelado se leía como un
 * score real. Regla: categoría sin datos -> se muestra n/d, nunca el 50
 * interno (placeholder de forma que NO entra en el score general: los pesos
 * se renormalizan sobre las categorías con datos, criterio único con el
 * embudo backend; ver renormalizedCategoryScore en propicksValidation).
 * Categoría con datos -> su score real.
 */
export type CategoryKey = 'value' | 'growth' | 'profitability' | 'cashFlow' | 'momentum' | 'debtLiquidity';

const NEUTRAL_FACT_FLAGS: Record<CategoryKey, string[]> = {
    value: ['valoracion_neutral_sin_datos'],
    growth: ['crecimiento_neutral_sin_datos'],
    profitability: ['moat_neutral_sin_datos'],
    cashFlow: ['fcf_neutral_sin_datos'],
    momentum: ['momentum_neutral_sin_datos'],
    debtLiquidity: ['deuda_neutral_sin_datos', 'deuda_neutral_banco'],
};

export type CategoryDisplay = { kind: 'score'; value: number } | { kind: 'neutral' };

export function categoryDisplay(pick: ProPick, key: CategoryKey): CategoryDisplay {
    const flags = NEUTRAL_FACT_FLAGS[key];
    if (flags.some((flag) => pick.facts?.[flag] === 'si')) {
        return { kind: 'neutral' };
    }
    return { kind: 'score', value: pick.categoryScores[key] };
}

/**
 * True si TODOS los picks tienen la categoría neutral en este run (p.ej.
 * momentum sin series de precios para el universo): ordenar por ella es
 * ordenar por una constante y el filtro debe marcarla como n/d.
 */
export function allNeutralCategory(picks: ProPick[], key: CategoryKey): boolean {
    return picks.length > 0 && picks.every((pick) => categoryDisplay(pick, key).kind === 'neutral');
}
