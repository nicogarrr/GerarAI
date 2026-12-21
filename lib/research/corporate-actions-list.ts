/**
 * Lista de Acciones corporativas sin ruido duplicado ni histórico.
 *
 * Causa (auditoría 2026-12-15): la pantalla enseñaba un solo ticker —
 * el historial completo de splits de una empresa llenaba la primera
 * página —, el mismo split aparecía dos veces (filas duplicadas ya en
 * BD de ingestas anteriores al dedup ±3 días del proveedor, o creado a
 * mano sobre el del proveedor) y los splits anteriores a la primera
 * operación («histórico, ya reflejado») se mezclaban con los
 * accionables. Este módulo es la única regla de presentación:
 * deduplicar el mismo evento y separar el histórico, para que la
 * cabecera de la página y la tabla cuenten el mismo universo y
 * visibles + ocultos fuera de cartera + históricos ocultos = total.
 */

export type CorporateActionLike = Record<string, unknown>;

/** Split anterior a la primera operación: ya reflejado, nada que aplicar. */
export function isHistoricalCorporateAction(record: CorporateActionLike): boolean {
    return record.historical === true && record.applied !== true;
}

function eventKey(record: CorporateActionLike): string | null {
    // BN y BN.TO (o SAN y SAN.MC) son la misma empresa en dos bolsas: el
    // mismo split servido por ambas no son dos eventos.
    const ticker = String(record.ticker ?? '').trim().toUpperCase().split('.')[0];
    const type = String(record.action_type ?? '');
    // La fecha puede venir como día o como instante: identidad por día.
    const date = String(record.effective_date ?? '').slice(0, 10);
    if (!ticker || !type || !date) return null;
    // El mismo evento económico: mismo ticker, tipo y fecha de efecto y
    // mismo ratio (splits) o mismo importe/divisa (dividendos). Sin
    // ratio ni importe no se puede afirmar que sean el mismo evento
    // (p. ej. dos spin-offs el mismo día): se conservan ambos.
    if (typeof record.ratio === 'number' && Number.isFinite(record.ratio)) {
        return `${ticker}|${type}|${date}|ratio:${record.ratio.toFixed(6)}`;
    }
    if (typeof record.amount_per_share === 'number' && Number.isFinite(record.amount_per_share)) {
        return `${ticker}|${type}|${date}|amount:${record.amount_per_share.toFixed(6)}|${String(record.currency ?? '').trim().toUpperCase()}`;
    }
    return null;
}

/** Entre duplicados manda la fila con más verdad: aplicada > en cartera. */
function rank(record: CorporateActionLike): number {
    if (record.applied === true) return 2;
    if (record.in_portfolio === true) return 1;
    return 0;
}

/**
 * Una fila por evento. Conserva el orden de primera aparición; si un
 * duplicado posterior está aplicado (o en cartera) y el primero no,
 * se queda ese en la posición del primero.
 */
export function dedupeCorporateActions<T extends CorporateActionLike>(records: readonly T[], ticker?: string | null): T[] {
    const out: T[] = [];
    const indexByKey = new Map<string, number>();
    for (const record of records) {
        // El ticker explícito va primero: la clave de evento unifica alias de mercado.
        if (ticker && String(record.ticker ?? '').toUpperCase() !== ticker) continue;
        const key = eventKey(record);
        if (key === null) {
            out.push(record);
            continue;
        }
        const existingIndex = indexByKey.get(key);
        if (existingIndex === undefined) {
            indexByKey.set(key, out.length);
            out.push(record);
        } else if (rank(record) > rank(out[existingIndex])) {
            out[existingIndex] = record;
        }
    }
    return out;
}

/** En cartera según el backend; sin `in_portfolio`, manda `no_position`. */
export function isInPortfolioCorporateAction(record: CorporateActionLike): boolean {
    return typeof record.in_portfolio === 'boolean'
        ? record.in_portfolio
        : record.no_position !== true;
}

export type CorporateActionsHeaderCounts = {
    /** Filas que la tabla muestra al abrir (cartera o ticker, sin histórico). */
    visible: number;
    /** Históricos ocultos dentro de ese mismo alcance. */
    historicalHidden: number;
    total: number;
};

/**
 * Conteos de cabecera que cuadran con la tabla al abrir. Antes la cabecera
 * anunciaba «13 en tu cartera» y la tabla mostraba 1 fila: los otros 12
 * eran históricos ocultos por defecto y el número no lo decía.
 */
export function corporateActionsHeaderCounts(
    records: readonly CorporateActionLike[],
    ticker?: string | null,
): CorporateActionsHeaderCounts {
    const inScope = records.filter((record) => (ticker
        ? String(record.ticker ?? '').toUpperCase() === ticker
        : isInPortfolioCorporateAction(record)));
    const historicalHidden = inScope.filter(isHistoricalCorporateAction).length;
    return {
        visible: inScope.length - historicalHidden,
        historicalHidden,
        total: records.length,
    };
}

/**
 * Orden de lectura: primero lo que viene (fecha ascendente desde hoy),
 * después lo pasado (descendente). Antes todo iba descendente y un
 * evento futuro lejano tapaba el de mañana.
 */
export function sortCorporateActions<T extends CorporateActionLike>(
    records: readonly T[],
    today: string,
): T[] {
    const day = (row: T) => String(row.effective_date ?? '').slice(0, 10);
    return [...records].sort((a, b) => {
        const da = day(a); const db = day(b);
        const aFuture = da >= today; const bFuture = db >= today;
        if (aFuture !== bFuture) return aFuture ? -1 : 1;
        return aFuture ? da.localeCompare(db) : db.localeCompare(da);
    });
}

/** Igual que el motor: el split anunciado no cambia las unidades hasta su día UTC. */
export function isFutureSplit(record: CorporateActionLike, today: string): boolean {
    return (record.action_type === 'split' || record.action_type === 'reverse_split')
        && typeof record.effective_date === 'string'
        && record.effective_date.slice(0, 10) > today;
}

/** Pendientes de aplicar ahora, no el total de eventos anunciados. */
export function countPendingCorporateActions(
    records: readonly CorporateActionLike[],
    today = new Date().toISOString().slice(0, 10),
): number {
    return records.filter((record) =>
        record.action_type !== 'dividend'
        && record.applied !== true
        && !isFutureSplit(record, today)
        && !isHistoricalCorporateAction(record)
        && isInPortfolioCorporateAction(record)).length;
}
