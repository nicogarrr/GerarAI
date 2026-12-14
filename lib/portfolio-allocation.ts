/**
 * Datos del donut de distribución de /portfolio. Decisión de producto
 * (11 oct 2026): los pesos se reparten SOLO entre las posiciones
 * (suman 100%) y la caja/margen se muestra como línea aparte fuera del
 * donut. Con caja negativa (margen), pesos sobre el valor total darían
 * porcentajes >100%: matemáticamente cierto y visualmente absurdo.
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

/** Símbolo reservado de la caja. Ya no es segmento del donut; lo conserva
 *  AllocationTooltip por compatibilidad con datos antiguos. */
export const CASH_SLICE_SYMBOL = "Caja";

export function buildAllocationSlices(holdings: AllocationHolding[]): AllocationSliceData[] {
    const known = holdings.filter(
        (holding): holding is AllocationHolding & { value: number } => holding.value !== null,
    );
    const positionsValue = known.reduce((sum, holding) => sum + holding.value, 0);
    return known
        .map((holding) => ({
            symbol: holding.symbol,
            value: holding.value,
            gain: holding.gain,
            gainPercent: holding.gainPercent,
            percentage: positionsValue > 0 ? (holding.value / positionsValue) * 100 : 0,
        }))
        .sort((a, b) => b.value - a.value);
}
