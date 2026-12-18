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
    | {
        kind: 'mixed';
        cash: string;
        positions: string;
        /** Fecha más reciente de cada lado cuando el propio lado mezcla
         *  fechas (posiciones de dos días, caja de dos extractos): sin
         *  esto, caja y posición más antigua del mismo día se declaraban
         *  «foto única» aunque el total mezclara posiciones de otro día. */
        cashNewest?: string;
        positionsNewest?: string;
        /** false cuando la mezcla es solo entre posiciones (sin caja):
         *  no se finge una fecha de caja en la declaración. */
        hasCash?: boolean;
    }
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
    cashNewestAsOf?: string | null;
    positionsNewestAsOf?: string | null;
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
    const cashNewest = summary.cashNewestAsOf || cash;
    const positionsNewest = summary.positionsNewestAsOf || positions;
    if (!hasCash) {
        if (!positions) return { kind: 'undated' };
        // Sin caja pero con posiciones de varios días el total también
        // mezcla fechas: se declara el rango, no una foto única.
        return positionsNewest && positionsNewest !== positions
            ? { kind: 'mixed', cash: positions, positions, positionsNewest, hasCash: false }
            : { kind: 'single', date: positions };
    }
    if (cash && positions) {
        const sameCut = cash === positions
            && cashNewest === cash && positionsNewest === positions;
        return sameCut
            ? { kind: 'single', date: cash }
            : {
                kind: 'mixed',
                cash,
                positions,
                hasCash: true,
                ...(cashNewest && cashNewest !== cash ? { cashNewest } : {}),
                ...(positionsNewest && positionsNewest !== positions ? { positionsNewest } : {}),
            };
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
    qualityDates: {
        cashDate?: string | null;
        positionsDate?: string | null;
        cashNewest?: string | null;
        positionsNewest?: string | null;
    } | null,
): PortfolioAsOf {
    return portfolioAsOf({
        ...summary,
        cashAsOf: summary.cashAsOf ?? qualityDates?.cashDate ?? null,
        positionsAsOf: summary.positionsAsOf ?? qualityDates?.positionsDate ?? null,
        cashNewestAsOf: qualityDates?.cashNewest ?? null,
        positionsNewestAsOf: qualityDates?.positionsNewest ?? null,
    });
}

/**
 * Declaración de fecha del total, única para Inicio y Cartera: clave
 * i18n y fechas en crudo (cada superficie formatea con su locale).
 * Con rango en algún lado se declara el rango entero; «foto única»
 * solo cuando caja y posiciones comparten un único corte.
 */
export function portfolioAsOfDeclaration(asOf: PortfolioAsOf): {
    key:
        | 'portfolio.summary.cashPositionsAsOf'
        | 'portfolio.summary.cashPositionsRangeAsOf'
        | 'portfolio.summary.positionsRangeAsOf'
        | 'portfolio.summary.cashRangeAsOf'
        | 'portfolio.summary.asOfSingle'
        | 'portfolio.summary.cashUndatedPositions'
        | 'portfolio.summary.positionsUndatedCash'
        | 'portfolio.summary.asOfUndated';
    dates: Record<string, string>;
} {
    switch (asOf.kind) {
        case 'single':
            return { key: 'portfolio.summary.asOfSingle', dates: { date: asOf.date } };
        case 'cash-undated':
            return { key: 'portfolio.summary.cashUndatedPositions', dates: { positions: asOf.positions } };
        case 'positions-undated':
            return { key: 'portfolio.summary.positionsUndatedCash', dates: { cash: asOf.cash } };
        case 'undated':
            return { key: 'portfolio.summary.asOfUndated', dates: {} };
        case 'mixed': {
            const positionsRange = Boolean(asOf.positionsNewest && asOf.positionsNewest !== asOf.positions);
            const cashRange = Boolean(asOf.cashNewest && asOf.cashNewest !== asOf.cash);
            if (asOf.hasCash === false && positionsRange) {
                return {
                    key: 'portfolio.summary.positionsRangeAsOf',
                    dates: { positions: asOf.positions, positionsNewest: asOf.positionsNewest as string },
                };
            }
            if (positionsRange && cashRange) {
                return {
                    key: 'portfolio.summary.cashPositionsRangeAsOf',
                    dates: {
                        positions: asOf.positions, positionsNewest: asOf.positionsNewest as string,
                        cash: asOf.cash, cashNewest: asOf.cashNewest as string,
                    },
                };
            }
            if (positionsRange) {
                return {
                    key: 'portfolio.summary.cashPositionsRangeAsOf',
                    dates: {
                        positions: asOf.positions, positionsNewest: asOf.positionsNewest as string,
                        cash: asOf.cash, cashNewest: asOf.cash,
                    },
                };
            }
            if (cashRange) {
                return {
                    key: 'portfolio.summary.cashRangeAsOf',
                    dates: { positions: asOf.positions, cash: asOf.cash, cashNewest: asOf.cashNewest as string },
                };
            }
            return {
                key: 'portfolio.summary.cashPositionsAsOf',
                dates: { cash: asOf.cash, positions: asOf.positions },
            };
        }
    }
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

export type AggregatedUnitCostRow = {
    quantity: number;
    avgPrice: number | null;
    avgPriceUnverified?: number | null;
    costReviewMessage?: string | null;
    nativeCurrency: string;
};

/**
 * Precio medio de la posición agregada (varias filas del mismo símbolo),
 * con la MISMA regla que la línea «Tu precio medio» del gráfico
 * (stored_holding en el backend): solo filas abiertas, sin cortos, una
 * sola divisa nativa y coste efectivo por fila —el verificado, o la
 * estimación etiquetada si esa fila está en revisión—. Antes el panel
 * ponderaba el avgPrice crudo de todas las filas (cerradas incluidas,
 * cortos incluidos) y exigía estimación sin verificar en TODAS: con una
 * fila verificada y otra en revisión el gráfico pintaba la cifra
 * combinada y el panel un «en revisión» sin cifra; con una fila cerrada
 * sin coste el panel decía N/D y el gráfico sí pintaba línea.
 * Sin coste efectivo en alguna fila abierta no hay cifra en ninguna de
 * las dos superficies: null, nunca la media parcial.
 */
export function aggregatedUnitCost(rows: readonly AggregatedUnitCostRow[]): {
    avgPrice: number | null;
    avgPriceUnverified: number | null;
    anyCostReview: boolean;
} {
    const active = rows.filter((row) => row.quantity !== 0);
    const anyCostReview = active.some((row) => Boolean(row.costReviewMessage));
    const none = { avgPrice: null, avgPriceUnverified: null, anyCostReview };
    if (active.length === 0) return none;
    if (active.some((row) => !Number.isFinite(row.quantity) || row.quantity < 0)) return none;
    if (!active.every((row) => row.nativeCurrency === active[0].nativeCurrency)) return none;
    const effective = active.map((row) =>
        finite(row.costReviewMessage ? row.avgPriceUnverified : row.avgPrice));
    if (effective.some((cost) => cost === null || cost <= 0)) return none;
    const quantity = active.reduce((sum, row) => sum + row.quantity, 0);
    if (quantity <= 0) return none;
    const weighted = active.reduce(
        (sum, row, index) => sum + (effective[index] as number) * row.quantity, 0,
    ) / quantity;
    if (!Number.isFinite(weighted) || weighted <= 0) return none;
    return anyCostReview
        ? { avgPrice: null, avgPriceUnverified: weighted, anyCostReview }
        : { avgPrice: weighted, avgPriceUnverified: null, anyCostReview };
}
