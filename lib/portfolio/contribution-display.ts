/**
 * Presentación honesta de «Contribución por posición» (/portfolio/intelligence).
 *
 * Medido en prod (390 px): 1/6 posiciones calculables, KO con «100,0 %» de peso
 * aunque pesa 0,6 % en la cartera (es el 100 % del total de las calculables,
 * que es solo ella) y «N/D (sin registro de transacciones)» repetido en cada
 * fila, empujando la columna P&L fuera de la vista.
 *
 * Reglas: con cobertura parcial el peso sobre el total NO se muestra (N/D con
 * explicación): no es comparable con el peso real y 100 % engaña. El motivo de
 * un N/D se dice una vez en un resumen sobre la tabla; la celda lleva N/D y el
 * motivo en `title`/texto para lector de pantalla.
 */

export type ContributionCoverage = { positions: number; with_contribution: number };

/** Cobertura parcial: no todas las posiciones tienen contribución calculable (0/0 no es parcial). */
export function isPartialContribution(coverage: ContributionCoverage): boolean {
    return coverage.with_contribution < coverage.positions;
}

/** Peso a mostrar: null (= N/D) con cobertura parcial; si no, el del backend. */
export function contributionShareToShow(share: number | null | undefined, coverage: ContributionCoverage): number | null {
    if (isPartialContribution(coverage)) return null;
    return share === null || share === undefined || !Number.isFinite(share) ? null : share;
}

/** Motivos de las filas sin P&L, contados y ordenados de más a menos frecuentes (empate: orden alfabético). */
export function missingReasonCounts(rows: ReadonlyArray<{ contribution_pnl: number | null; reason?: string | null }>, fallbackReason: string): Array<{ reason: string; count: number }> {
    const counts = new Map<string, number>();
    for (const row of rows) {
        if (row.contribution_pnl !== null) continue;
        const reason = row.reason && row.reason.trim() ? row.reason : fallbackReason;
        counts.set(reason, (counts.get(reason) ?? 0) + 1);
    }
    return [...counts.entries()]
        .map(([reason, count]) => ({ reason, count }))
        .sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason));
}
