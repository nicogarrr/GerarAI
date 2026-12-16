/**
 * «Crecimiento implícito» (idea Jera Value / Tracking Alpha) en la caja de Reverse DCF:
 * qué crecimiento perpetuo descuenta el precio, de qué años sale el valor y cómo cambia
 * el crecimiento exigido si el WACC o el margen FCF se mueven un poco.
 */

export type ImpliedValueSplit = { years_1_5: number; years_6_10: number; years_11_plus: number };
export type ImpliedSensitivity = { wacc: number[]; fcf_margin: number[]; required_growth: Array<Array<number | null>> };

// Formato y rótulos por locale (la ficha tiene edición en): los porcentajes
// siguen al locale y los rótulos se traducen; WACC es término universal.
// es-ES con espacio («90 %», como formatPercent); en-US sin espacio («90%»).
const pct = (value: number, digits: number, locale: 'es' | 'en') =>
    `${(value * 100).toLocaleString(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits })}${locale === 'en' ? '%' : ' %'}`;

const SPLIT_LABELS = {
    es: ['Años 1–5', 'Años 6–10', 'Año 11 en adelante'],
    en: ['Years 1–5', 'Years 6–10', 'Year 11 onwards'],
} as const;

export interface ImpliedGrowthView {
    perpetual: string | null;
    split: Array<{ label: string; share: string; width: number }>;
    grid: { columns: string[]; rows: Array<{ label: string; cells: Array<{ text: string; base: boolean }> }> } | null;
}

/** Textos ya formateados para la ficha; null en cada parte si el dato no existe (nunca se inventa). */
export function impliedGrowthView(input: { implied_perpetual_growth?: number | null; value_split?: ImpliedValueSplit | null; sensitivity?: ImpliedSensitivity | null }, locale: 'es' | 'en' = 'es'): ImpliedGrowthView {
    const labels = SPLIT_LABELS[locale];
    const marginWord = locale === 'en' ? 'Margin' : 'Margen';
    const perpetual = typeof input.implied_perpetual_growth === 'number' && Number.isFinite(input.implied_perpetual_growth)
        ? pct(input.implied_perpetual_growth, 1, locale)
        : null;
    const s = input.value_split;
    // Un reparto que no suma ~100 % o trae NaN/negativos no es un reparto:
    // pintarlo daba «NaN %» y barras sin sentido en la ficha profesional.
    // Se retiene entero antes que mostrar expectativas imposibles.
    const shares = s ? [s.years_1_5, s.years_6_10, s.years_11_plus] : [];
    const splitUsable = shares.length === 3
        && shares.every((share) => Number.isFinite(share) && share >= 0 && share <= 1)
        && Math.abs(shares.reduce((total, share) => total + share, 0) - 1) <= 0.02;
    const split = splitUsable
        ? ([0, 1, 2] as const).map((index) => ({
            label: labels[index],
            share: pct(shares[index], 0, locale),
            width: Math.max(0, Math.min(100, Math.round(shares[index] * 100))),
        }))
        : [];
    const g = input.sensitivity;
    const grid = g && g.wacc.length === 3 && g.fcf_margin.length === 3
        && g.wacc.every((value) => Number.isFinite(value))
        && g.fcf_margin.every((value) => Number.isFinite(value))
        ? {
            columns: g.fcf_margin.map((margin) => `${marginWord} ${pct(margin, 1, locale)}`),
            rows: g.wacc.map((wacc, i) => ({
                label: `WACC ${pct(wacc, 1, locale)}`,
                cells: g.fcf_margin.map((_, j) => {
                    const value = g.required_growth[i]?.[j];
                    return { text: typeof value === 'number' && Number.isFinite(value) ? pct(value, 1, locale) : '—', base: i === 1 && j === 1 };
                }),
            })),
        }
        : null;
    return { perpetual, split, grid };
}
