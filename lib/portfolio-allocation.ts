/**
 * Datos del reparto de /portfolio. Decisión de producto (11 oct 2026):
 * los pesos se reparten SOLO entre las posiciones y la caja/margen se
 * muestra como línea aparte. El denominador es la exposición bruta
 * Σ|posición| (la misma base que el peso de Riesgo con deuda): con un
 * corto, dividir por el equity firmado inflaba cada peso (largo 150 +
 * corto −50: 150 %/−50 % frente a 75 %/−25 % en Riesgo). El signo se
 * conserva —un corto pesa en negativo— y las magnitudes suman 100 %.
 */
export type AllocationHolding = {
    symbol: string;
    /** null = sin valor conocido: fuera del donut, nunca un segmento a 0. */
    value: number | null;
    gain: number | null;
    gainPercent: number | null;
};

export type AllocationSliceData = Omit<AllocationHolding, 'value'> & {
    value: number;
    percentage: number;
};

/** Símbolo reservado para datos antiguos. La caja no entra en el reparto. */
export const CASH_SLICE_SYMBOL = "Caja";

export function buildAllocationSlices(holdings: AllocationHolding[]): AllocationSliceData[] {
    const known = holdings.filter(
        (holding): holding is AllocationHolding & { value: number } => holding.value !== null,
    );
    const grossValue = known.reduce((sum, holding) => sum + Math.abs(holding.value), 0);
    return known
        .map((holding) => ({
            symbol: holding.symbol,
            value: holding.value,
            gain: holding.gain,
            gainPercent: holding.gainPercent,
            percentage: grossValue > 0 ? (holding.value / grossValue) * 100 : 0,
        }))
        .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
}
