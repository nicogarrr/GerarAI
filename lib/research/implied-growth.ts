/**
 * «Crecimiento implícito» (idea Jera Value / Tracking Alpha) en la caja de Reverse DCF:
 * qué crecimiento perpetuo descuenta el precio, de qué años sale el valor y cómo cambia
 * el crecimiento exigido si el WACC o el margen FCF se mueven un poco.
 */

export type ImpliedValueSplit = { years_1_5: number; years_6_10: number; years_11_plus: number };
export type ImpliedSensitivity = { wacc: number[]; fcf_margin: number[]; required_growth: Array<Array<number | null>> };

const pct = (value: number, digits = 1) => `${(value * 100).toLocaleString('es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits })} %`;

export interface ImpliedGrowthView {
    perpetual: string | null;
    split: Array<{ label: string; share: string; width: number }>;
    grid: { columns: string[]; rows: Array<{ label: string; cells: Array<{ text: string; base: boolean }> }> } | null;
}

/** Textos ya formateados para la ficha; null en cada parte si el dato no existe (nunca se inventa). */
export function impliedGrowthView(input: { implied_perpetual_growth?: number | null; value_split?: ImpliedValueSplit | null; sensitivity?: ImpliedSensitivity | null }): ImpliedGrowthView {
    const perpetual = typeof input.implied_perpetual_growth === 'number' && Number.isFinite(input.implied_perpetual_growth)
        ? pct(input.implied_perpetual_growth)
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
        ? ([['Años 1–5', shares[0]], ['Años 6–10', shares[1]], ['Año 11 en adelante', shares[2]]] as const).map(([label, share]) => ({
            label,
            share: pct(share, 0),
            width: Math.max(0, Math.min(100, Math.round(share * 100))),
        }))
        : [];
    const g = input.sensitivity;
    const grid = g && g.wacc.length === 3 && g.fcf_margin.length === 3
        && g.wacc.every((value) => Number.isFinite(value))
        && g.fcf_margin.every((value) => Number.isFinite(value))
        ? {
            columns: g.fcf_margin.map((margin) => `Margen ${pct(margin)}`),
            rows: g.wacc.map((wacc, i) => ({
                label: `WACC ${pct(wacc)}`,
                cells: g.fcf_margin.map((_, j) => {
                    const value = g.required_growth[i]?.[j];
                    return { text: typeof value === 'number' && Number.isFinite(value) ? pct(value) : '—', base: i === 1 && j === 1 };
                }),
            })),
        }
        : null;
    return { perpetual, split, grid };
}
