/** Copy de cobertura calculado solo sobre las tarjetas de la selección visible. */
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import type { CategoryKey } from '@/lib/propicks/category-display';

/** Orden canónico de las seis categorías del embudo. */
export const CATEGORY_KEYS: readonly CategoryKey[] = [
    'value',
    'growth',
    'profitability',
    'cashFlow',
    'momentum',
    'debtLiquidity',
];

/** Etiqueta de la categoría en la caja del embudo (diccionario propicks.category.label.*). */
export const CATEGORY_LABEL_KEYS: Record<CategoryKey, TranslationKey> = {
    value: 'propicks.category.label.value',
    growth: 'propicks.category.label.growth',
    profitability: 'propicks.category.label.profitability',
    cashFlow: 'propicks.category.label.cashFlow',
    momentum: 'propicks.category.label.momentum',
    debtLiquidity: 'propicks.category.label.debtLiquidity',
};

/**
 * Qué falta para que la categoría discrimine (diccionario
 * propicks.category.neutralCause.*). Una frase por categoría, con la
 * métrica que el embudo lee (lib/actions/propicks-funnel.actions.ts):
 * cfroi_approx + wacc, revenue_cagr, quality_moat_score_v2, fcf_margin_5y,
 * momentum_12m y net_debt_to_ebitda (que no aplica a bancos).
 */
export const CATEGORY_CAUSE_KEYS: Record<CategoryKey, TranslationKey> = {
    value: 'propicks.category.neutralCause.value',
    growth: 'propicks.category.neutralCause.growth',
    profitability: 'propicks.category.neutralCause.profitability',
    cashFlow: 'propicks.category.neutralCause.cashFlow',
    momentum: 'propicks.category.neutralCause.momentum',
    debtLiquidity: 'propicks.category.neutralCause.debtLiquidity',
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
    t: TranslateFn,
): CategoryNeutralNote | null {
    if (!pickCount) return null;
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
        category: t(CATEGORY_LABEL_KEYS[key]),
        missing: missingByCategory[key] ?? 0,
        picks: pickCount,
        cause: t(CATEGORY_CAUSE_KEYS[key]),
    })).join('; ');
    const summary = noCoverage
        ? t('propicks.content.coverageNone')
        : t('propicks.content.coveragePartial', { details });
    return { marker: '~', missingKeys, text: `${summary} ${t('propicks.content.coverageNeutral')}` };
}
