// Reglas canónicas ÚNICAS de Cartera e Inicio para tres cifras que se
// leían distinto en cada pantalla (auditoría 2026-12-15):
//
// 1. Patrimonio neto: posiciones (bruto) + caja positiva − deuda de
//    margen = neto. Inicio pintaba solo el neto: con efectivo negativo
//    (≈ −4.200 €) el total bajaba sin explicación y no cuadraba a ojo
//    con la suma de posiciones. Cartera sí lo desglosaba, pero cada
//    superficie derivaba caja/deuda a su manera (si el split del
//    backend faltaba, «RV + caja −4.200» con el signo dentro).
// 2. Fecha de corte (as-of): una sola declaración. Caja y posiciones
//    pueden venir de fotos de días distintos; si falta una fecha se
//    dice, nunca se mezcla en silencio ni se hereda la otra. El
//    instante de cálculo (valuedAt) no es la fecha de la foto.
// 3. Coste sin verificar: su procedencia viaja con la cifra. Derivado
//    de las operaciones reales del ledger no es lo mismo que el
//    extracto IBKR con la divisa sin verificar, y si el ledger cubre
//    otra cantidad de acciones que la posición, se declara.
//
// Funciones puras, sin red ni formato: la UI formatea con su locale.
// Ninguna cifra se inventa: sin split se deriva del signo de la caja
// neta (aritmética, no un dato nuevo) y sin fecha se declara ausente.

export type NetWorthBreakdown = {
    /** Valor bruto de las posiciones en divisa base. */
    equityValue: number;
    /** Saldos de caja positivos en divisa base (>= 0). */
    cashAssets: number;
    /** Saldo deudor / margen en divisa base (>= 0, resta). */
    marginDebt: number;
    /** Caja neta = cashAssets − marginDebt (puede ser negativa). */
    cashNet: number;
    /** Patrimonio neto publicado (el mismo en Inicio y Cartera). */
    totalValue: number;
    /** true si equity + caja − deuda reproduce el neto al céntimo. */
    reconciles: boolean;
    /** true si hay deuda que explicar (split o caja neta negativa). */
    hasDebt: boolean;
};

function finite(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/**
 * Desglose bruto/caja/deuda/neto desde el resumen compartido.
 * Con split del backend se usa tal cual; sin él, la caja neta negativa
 * ES deuda (no «caja −4.200» sumada con signo) y la positiva es caja.
 */
export function netWorthBreakdown(summary: {
    equityValue: number;
    cash: number;
    cashAssets?: number | null;
    marginDebt?: number | null;
    totalValue: number;
}): NetWorthBreakdown {
    const equityValue = finite(summary.equityValue) ?? 0;
    const cashNetInput = finite(summary.cash) ?? 0;
    const totalValue = finite(summary.totalValue) ?? equityValue + cashNetInput;
    const splitAssets = finite(summary.cashAssets);
    const splitDebt = finite(summary.marginDebt);
    const hasSplit = splitAssets !== null && splitDebt !== null;
    const cashAssets = hasSplit ? Math.max(splitAssets, 0) : Math.max(cashNetInput, 0);
    const marginDebt = hasSplit ? Math.max(splitDebt, 0) : Math.max(-cashNetInput, 0);
    const cashNet = cashAssets - marginDebt;
    return {
        equityValue,
        cashAssets,
        marginDebt,
        cashNet,
        totalValue,
        // Tolerancia de un céntimo: el backend redondea cada componente
        // y el neto sale de los componentes redondeados.
        reconciles: Math.abs(equityValue + cashNet - totalValue) <= 0.011,
        hasDebt: marginDebt > 0,
    };
}

export type PortfolioAsOf =
    | { kind: 'single'; date: string }
    | { kind: 'mixed'; cash: string; positions: string }
    | { kind: 'cash-undated'; positions: string }
    | { kind: 'positions-undated'; cash: string }
    | { kind: 'undated' };

/**
 * Una sola declaración de fecha para el total. La caja solo fecha el
 * total si hay caja o deuda distinta de cero: sin caja, la fecha es la
 * de las posiciones y no se finge una foto de caja. Con caja sin fecha
 * (o posiciones sin fecha) se declara la ausencia: el total mezcla
 * una foto fechada con otra sin fechar y eso se dice, no se calla.
 */
export function portfolioAsOf(summary: {
    cash: number;
    cashAssets?: number | null;
    marginDebt?: number | null;
    cashAsOf?: string | null;
    positionsAsOf?: string | null;
}): PortfolioAsOf {
    const breakdown = netWorthBreakdown({
        equityValue: 0,
        cash: summary.cash,
        cashAssets: summary.cashAssets,
        marginDebt: summary.marginDebt,
        totalValue: 0,
    });
    const hasCash = breakdown.cashAssets !== 0 || breakdown.marginDebt !== 0;
    const cash = summary.cashAsOf || null;
    const positions = summary.positionsAsOf || null;
    if (!hasCash) {
        return positions ? { kind: 'single', date: positions } : { kind: 'undated' };
    }
    if (cash && positions) {
        return cash === positions
            ? { kind: 'single', date: cash }
            : { kind: 'mixed', cash, positions };
    }
    if (positions) return { kind: 'cash-undated', positions };
    if (cash) return { kind: 'positions-undated', cash };
    return { kind: 'undated' };
}

/**
 * La misma declaración de foto con el respaldo de calidad de datos YA
 * integrado: si el resumen no trae cash_as_of/positions_as_of, mandan las
 * fechas de quality (misma fuente que la línea de frescura). Inicio y
 * Cartera la comparten: sin este punto único, una superficie declaraba
 * «sin fecha» mientras la otra fechaba la misma cartera (IAW-04).
 */
export function portfolioAsOfWithQuality(
    summary: {
        cash: number;
        cashAssets?: number | null;
        marginDebt?: number | null;
        cashAsOf?: string | null;
        positionsAsOf?: string | null;
    },
    qualityDates: { cashDate?: string | null; positionsDate?: string | null } | null,
): PortfolioAsOf {
    return portfolioAsOf({
        ...summary,
        cashAsOf: summary.cashAsOf ?? qualityDates?.cashDate ?? null,
        positionsAsOf: summary.positionsAsOf ?? qualityDates?.positionsDate ?? null,
    });
}

/** Desfase entre los cortes de caja y posiciones que realmente se muestran. */
export function portfolioSnapshotLag(cash: string, positions: string): number | null {
    const day = (value: string) => {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return NaN;
        const timestamp = Date.parse(value);
        return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0, 10) === value ? timestamp : NaN;
    };
    const lag = (day(positions) - day(cash)) / 86_400_000;
    return Number.isFinite(lag) ? lag : null;
}

export type UnverifiedCostBasis = 'trades_ledger' | 'stored_snapshot';

/**
 * Procedencia del coste sin verificar, tal como la declara el backend
 * (cost_unverified.basis). Cualquier otro valor es desconocido: se
 * etiqueta genérico «sin verificar», nunca se adivina la fuente.
 */
export function unverifiedCostBasis(value: unknown): UnverifiedCostBasis | null {
    return value === 'trades_ledger' || value === 'stored_snapshot' ? value : null;
}

/**
 * El coste derivado del ledger cubre las acciones de las operaciones
 * importadas; si esa cantidad no es la de la posición actual, el coste
 * medio es una estimación sobre otra cantidad y la fila lo declara
 * (el backend escala el coste total, pero el medio viene del ledger).
 */
export function ledgerQuantityDiffers(
    tradesQuantity: number | null | undefined,
    positionQuantity: number | null | undefined,
): boolean {
    const trades = finite(tradesQuantity);
    const position = finite(positionQuantity);
    if (trades === null || position === null) return false;
    return Math.abs(trades - position) > 0.000001;
}
