/** Copy de cobertura calculado solo sobre las tarjetas de la selección visible. */
import type { TranslateFn } from '@/lib/i18n/translate';
import type { CategoryKey } from '@/lib/propicks/category-display';

/** Idioma del texto (el módulo es puro: el componente le pasa el locale activo). */
export type CategoryNoteLocale = 'es' | 'en';

/** Orden canónico de las seis categorías del embudo. */
export const CATEGORY_KEYS: readonly CategoryKey[] = [
    'value',
    'growth',
    'profitability',
    'cashFlow',
    'momentum',
    'debtLiquidity',
];

/** Etiqueta de la categoría en la caja del embudo. */
export const CATEGORY_LABEL_ES: Record<CategoryKey, string> = {
    value: 'Rentabilidad sobre coste del capital',
    growth: 'Crecimiento',
    profitability: 'Rentabilidad',
    cashFlow: 'Flujo de caja',
    momentum: 'Momentum',
    debtLiquidity: 'Deuda y liquidez',
};

/**
 * Qué falta para que la categoría discrimine. Una frase por categoría, con la
 * métrica que el embudo lee (lib/actions/propicks-funnel.actions.ts):
 * cfroi_approx + wacc, revenue_cagr, quality_moat_score_v2, fcf_margin_5y,
 * momentum_12m y net_debt_to_ebitda (que no aplica a bancos).
 */
export const CATEGORY_NEUTRAL_CAUSE: Record<CategoryKey, string> = {
    value: 'faltan la rentabilidad del capital en caja o su coste',
    growth: 'sin historial suficiente para calcular el crecimiento anualizado de ingresos',
    profitability: 'sin el marcador de calidad auditado',
    cashFlow: 'sin el margen de flujo libre de 5 años',
    momentum: 'sin la serie de precios de 12 meses',
    debtLiquidity: 'sin deuda neta sobre EBITDA (no aplica a bancos)',
};

/** Etiqueta en inglés (mismo orden y claves que la española). */
export const CATEGORY_LABEL_EN: Record<CategoryKey, string> = {
    value: 'Return over cost of capital',
    growth: 'Growth',
    profitability: 'Profitability',
    cashFlow: 'Cash flow',
    momentum: 'Momentum',
    debtLiquidity: 'Debt & liquidity',
};

/** La misma causa que `CATEGORY_NEUTRAL_CAUSE`, en inglés. */
export const CATEGORY_NEUTRAL_CAUSE_EN: Record<CategoryKey, string> = {
    value: 'missing cash return on capital or its cost',
    growth: 'insufficient revenue history to calculate annualized growth',
    profitability: 'missing the audited quality score',
    cashFlow: 'missing the 5-year free cash flow margin',
    momentum: 'missing the 12-month price series',
    debtLiquidity: 'missing net debt to EBITDA (not applicable to banks)',
};

export type CategoryNeutralNote = {
    marker: '✓' | '~';
    text: string;
    missingKeys: CategoryKey[];
};

/** Counts use the same neutral flags that cause N/D in the cards. */
export function categoryNeutralNote(
    missingByCategory: Readonly<Partial<Record<CategoryKey, number>>>,
    pickCount: number,
    locale: CategoryNoteLocale,
    t: TranslateFn,
): CategoryNeutralNote | null {
    if (!pickCount) return null;
    const en = locale === 'en';
    const labels = en ? CATEGORY_LABEL_EN : CATEGORY_LABEL_ES;
    const causes = en ? CATEGORY_NEUTRAL_CAUSE_EN : CATEGORY_NEUTRAL_CAUSE;
    const missingKeys = CATEGORY_KEYS.filter((key) => (missingByCategory[key] ?? 0) > 0);
    if (missingKeys.length === 0) {
        return {
            marker: '✓',
            missingKeys,
            text: t('propicks.content.coverageFull', { categories: CATEGORY_KEYS.length, picks: pickCount }),
        };
    }
    const noCoverage = missingKeys.length === CATEGORY_KEYS.length && missingKeys.every((key) => missingByCategory[key] === pickCount);
    const details = missingKeys.map((key) => t('propicks.content.coverageDetail', {
        category: labels[key],
        missing: missingByCategory[key] ?? 0,
        picks: pickCount,
        cause: causes[key],
    })).join('; ');
    const summary = noCoverage
        ? t('propicks.content.coverageNone')
        : t('propicks.content.coveragePartial', { details });
    return { marker: '~', missingKeys, text: `${summary} ${t('propicks.content.coverageNeutral')}` };
}
