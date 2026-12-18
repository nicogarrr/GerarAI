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

/**
 * Subconjunto canónico del peso: posiciones ABIERTAS con valor conocido.
 * Una fila cerrada (cantidad 0 con valor rancio de IBKR/import) no es una
 * posición: Cartera (donut y tabla) la excluía del denominador, pero
 * Inicio, el resumen, la ficha, la watchlist y opciones la incluían, así
 * que el mismo peso salía distinto en cada pantalla (p. ej. 60 % en
 * Cartera frente a 30 % en Inicio con una cerrada de 1.000). Un corto
 * (cantidad < 0) sí es abierta. Sin cantidad declarada no se excluye:
 * el resumen siempre la trae y excluir por ausencia inventaría un cierre.
 * Valor desconocido o en suspensión también queda fuera (nunca 0).
 * Es el mismo subconjunto que el backend (quantity != 0 en las consultas
 * de peso de Cerebro/asistenta).
 */
export type WeightHolding = AllocationHolding & {
    quantity?: number | null;
    valueMissing?: boolean;
    valuationHold?: unknown;
};

export function valuedOpenHoldings<T extends WeightHolding>(holdings: readonly T[]): T[] {
    return holdings.filter(
        (holding) => holding.quantity !== 0
            && !holding.valueMissing
            && !holding.valuationHold
            && holding.value !== null
            && Number.isFinite(holding.value),
    );
}

/**
 * Peso (%) POR FILA sobre el bruto Σ|posición| del subconjunto canónico:
 * la misma empresa en dos carteras son dos filas con su peso cada una
 * (un Map por símbolo pisaba una con la otra en Inicio). Sin bruto
 * (todo a 0) no hay peso: mapa vacío, nunca un 0 % inventado.
 */
export function allocationWeightByHolding<T extends WeightHolding>(
    holdings: readonly T[],
): Map<T, number> {
    const known = valuedOpenHoldings(holdings);
    const gross = known.reduce((sum, holding) => sum + Math.abs(holding.value as number), 0);
    if (gross <= 0) return new Map();
    return new Map(known.map((holding) => [holding, ((holding.value as number) / gross) * 100]));
}

/**
 * Peso (%) POR SÍMBOLO: suma de las filas del símbolo sobre el mismo
 * denominador canónico. Es la cifra de la ficha y del badge de
 * watchlist (una empresa, un peso): el badge guardaba solo la última
 * fila y pintaba 10 % donde la ficha sumaba 40 % (BN 300 + 100 de 1.000).
 */
export function allocationWeightBySymbol(
    holdings: readonly WeightHolding[],
): Map<string, number> {
    const weights = new Map<string, number>();
    for (const [holding, percentage] of allocationWeightByHolding(holdings)) {
        const symbol = holding.symbol.trim().toUpperCase();
        weights.set(symbol, (weights.get(symbol) ?? 0) + percentage);
    }
    return weights;
}

/**
 * Las posiciones de mayor peso, en el mismo orden que el reparto de
 * Cartera (buildAllocationSlices: |valor| descendente sobre el bruto) y
 * que la prioridad por peso de la bandeja de alertas. Inicio ordenaba
 * su recorte por |G/P %|: una posición pequeña con mucha ganancia
 * encabezaba sobre la que de verdad mueve la cartera, sin decir el
 * criterio, y el orden no coincidía ni con Cartera ni con la bandeja.
 * El peso manda por magnitud (un corto del −25 % pesa como un largo
 * del 25 %); sin peso canónico (cerrada, sin valor o en suspensión)
 * la fila va tras las valoradas, nunca colada en el recorte por un
 * valor rancio. Empates deterministas: |valor| y símbolo.
 */
export function topHoldingsByWeight<T extends WeightHolding>(
    holdings: readonly T[],
    limit: number,
): T[] {
    const weights = allocationWeightByHolding(holdings);
    return [...holdings]
        .sort((a, b) => {
            const weightA = weights.get(a);
            const weightB = weights.get(b);
            if (weightA === undefined || weightB === undefined) {
                if (weightA !== weightB) return weightA === undefined ? 1 : -1;
            } else if (Math.abs(weightB) !== Math.abs(weightA)) {
                return Math.abs(weightB) - Math.abs(weightA);
            }
            const valueA = a.value === null ? -1 : Math.abs(a.value);
            const valueB = b.value === null ? -1 : Math.abs(b.value);
            if (valueB !== valueA) return valueB - valueA;
            return a.symbol.localeCompare(b.symbol);
        })
        .slice(0, Math.max(0, limit));
}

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
