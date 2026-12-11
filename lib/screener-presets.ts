import type { TranslationKey } from '@/lib/i18n/t';

/**
 * Filtros de un clic para el screener completo. Cada preset es un criterio
 * único que el motor ya sabe ejecutar; el enlace solo rellena la URL que la
 * página usa para lanzar la consulta. Los valores van en la unidad del
 * backend (0.15 = 15 %), igual que los guarda el formulario.
 */
export type ScreenerPresetOperator = '>' | '>=' | '<' | '<=' | '==' | '!=';

export type ScreenerPresetKey = 'roic' | 'netMargin' | 'growth' | 'lowDebt' | 'dividend' | 'marginOfSafety';

export type ScreenerPreset = {
    key: ScreenerPresetKey;
    labelKey: TranslationKey;
    left: string;
    operator: ScreenerPresetOperator;
    right: string;
};

export const SCREENER_PRESETS: readonly ScreenerPreset[] = [
    { key: 'roic', labelKey: 'screener.screens.presets.roic', left: 'roic', operator: '>=', right: '0.15' },
    { key: 'netMargin', labelKey: 'screener.screens.presets.netMargin', left: 'net_margin', operator: '>=', right: '0.15' },
    { key: 'growth', labelKey: 'screener.screens.presets.growth', left: 'revenue_growth', operator: '>=', right: '0.10' },
    { key: 'lowDebt', labelKey: 'screener.screens.presets.lowDebt', left: 'net_debt_to_ebitda', operator: '<=', right: '2' },
    { key: 'dividend', labelKey: 'screener.screens.presets.dividend', left: 'dividend_yield_ttm', operator: '>=', right: '0.03' },
    { key: 'marginOfSafety', labelKey: 'screener.screens.presets.marginOfSafety', left: 'margen_seguridad', operator: '>=', right: '0.20' },
];

export function screenerPresetHref(preset: ScreenerPreset): string {
    const params = new URLSearchParams({
        left: preset.left,
        operator: preset.operator,
        right: preset.right,
    });
    return `/screener?tab=filtros&${params.toString()}`;
}
