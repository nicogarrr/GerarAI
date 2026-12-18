import type { components } from '@/lib/research/openapi.generated';
// @ts-expect-error TS5097: extensión explícita para los guards node strip-types.
import { isNavCalendarDate } from './portfolio-nav.ts';

/** Only a continuous, complete, return-qualified suffix. Never bridge a missing return
 * or turn empty/partial snapshots into a chart of losses. Read-only, no backfill. */
export type PortfolioSnapshotPoint = components['schemas']['PortfolioSnapshotOut'];

/** Primera foto real tras una serie reconstruida (twr_rebuild): el TWR acumulado vuelve a 0 ahí. */
function isRebuildBase(row: PortfolioSnapshotPoint): boolean {
    return row.metadata?.twr_base_after_scope_change === true;
}

export function verifiedPortfolioHistory(rows: readonly PortfolioSnapshotPoint[], currency: string) {
    const sorted = [...rows].sort((a, b) => a.snapshot_date.localeCompare(b.snapshot_date));
    let valid: PortfolioSnapshotPoint[] = [];
    // Último tramo verificado cerrado por una foto incompleta posterior
    // (p. ej. la foto de hoy sin cobertura total): el gráfico muestra ese
    // tramo con su fecha de fin real en vez de quedarse vacío, sin puentear
    // el hueco ni inventar el tramo que falta.
    // TypeScript no sigue las asignaciones a una variable local dentro de
    // closeSegment. Guardar juntos el tramo y su fecha en una referencia.
    const previous: { closed?: { rows: PortfolioSnapshotPoint[]; rebuildReset: string | null } } = {};
    const closeSegment = () => {
        if (valid.length >= 2 && valid.at(-1)?.daily_return !== null) previous.closed = { rows: valid, rebuildReset };
        valid = [];
    };
    // Corte por reconstrucción: fecha de la base nueva cuando la serie visible
    // empieza justo ahí (cualquier otro reinicio posterior la anula).
    let rebuildReset: string | null = null;
    const seen = new Set<string>();
    for (const row of sorted) {
        if (seen.has(row.snapshot_date)) return undefined;
        seen.add(row.snapshot_date);
        if (isRebuildBase(row)) {
            closeSegment();
            rebuildReset = row.snapshot_date;
        }
        // La foto base real (la primera de la serie o la primera tras un
        // corte) llega del backend con daily_return/cumulative_twr a null:
        // no hay retorno que enlazar, pero su valor es real y es el primer
        // punto del gráfico. Exigirle retorno dejaba la serie un punto más
        // corta y, con base + una foto, el gráfico vacío pese a haber dos
        // valoraciones completas. Solo vale como arranque: el retorno de la
        // foto siguiente tiene que cuadrar contra ella (abajo).
        const isBase = row.daily_return === null && row.cumulative_twr === null;
        if (row.base_currency !== currency || row.pricing_coverage !== 1 ||
            !Number.isFinite(row.total_value_base) || row.total_value_base <= 0 ||
            !Number.isFinite(row.net_external_flow_base) ||
            (!isBase && (row.daily_return === null || !Number.isFinite(row.daily_return) ||
            row.cumulative_twr === null || !Number.isFinite(row.cumulative_twr))) ||
            !isNavCalendarDate(row.snapshot_date)) {
            closeSegment();
            if (!isRebuildBase(row)) rebuildReset = null;
            continue;
        }
        if (isBase) {
            // Una base nueva corta lo anterior: lo de antes no se puentea,
            // pero el tramo verificado previo queda como respaldo.
            closeSegment();
            valid = [row];
            if (!isRebuildBase(row)) rebuildReset = null;
            continue;
        }
        const prior = valid.at(-1);
        if (prior) {
            const impliedReturn = (row.total_value_base - row.net_external_flow_base) / prior.total_value_base - 1;
            // Tras una base el acumulado previo es 0 por definición.
            const impliedTwr = (1 + (prior.cumulative_twr ?? 0)) * (1 + (row.daily_return as number)) - 1;
            if (Math.abs(impliedReturn - (row.daily_return as number)) > 1e-7 ||
                Math.abs(impliedTwr - (row.cumulative_twr as number)) > 1e-7) {
                closeSegment();
                rebuildReset = null;
            }
        }
        valid.push(row);
    }
    // Dos puntos reales como mínimo y al menos un retorno que los enlace:
    // dos bases seguidas ya se redujeron a la última, así que esto exige
    // base + foto con retorno cuadrado, o dos fotos con retorno. Si el
    // tramo final no llega, vale el último tramo verificado cerrado.
    if (valid.length < 2 || valid.at(-1)?.daily_return === null) {
        const { closed } = previous;
        if (!closed) return undefined;
        valid = closed.rows;
        rebuildReset = closed.rebuildReset;
    }
    // TWR del tramo VISIBLE, no el acumulado desde el origen de la serie:
    // tras un hueco o un corte por incoherencia el tramo empieza a mitad de
    // serie y el cumulative_twr de la última foto incluye retornos de antes
    // de start_date (la gráfica fechaba un tramo y la cifra contaba otro).
    // Se compone de los mismos daily_returns que se publican, así TWR,
    // retornos y fechas cuentan siempre el mismo tramo.
    const dailyReturns = valid.flatMap((r) => r.daily_return === null ? [] : [r.daily_return]);
    return {
        dates: valid.map((r) => r.snapshot_date), nav: valid.map((r) => r.total_value_base),
        // Flujo externo de cada foto, alineado con dates/nav: sin él un
        // salto del total por aportación/retirada se leía como rentabilidad.
        flows: valid.map((r) => r.net_external_flow_base),
        // Solo retornos reales: la foto base (null) no aporta ninguno.
        daily_returns: dailyReturns,
        twr: dailyReturns.reduce((wealth, r) => wealth * (1 + r), 1) - 1,
        start_date: valid[0].snapshot_date, end_date: valid.at(-1)?.snapshot_date as string,
        // null = la serie no empieza en un corte de reconstrucción.
        rebuild_reset_date: rebuildReset,
        // Solo comunica el corte ya aplicado: no inferimos huecos por festivos o fines de semana.
        truncated_before: rebuildReset === null && valid.length < sorted.length,
    };
}

/** A cached tearsheet cannot qualify a different or incomplete return series. */
export function qualifiedHistoricalMetrics<T extends { n_observations: number; cumulative_return: number | null }>(
    rows: readonly PortfolioSnapshotPoint[], history: ReturnType<typeof verifiedPortfolioHistory>, metrics: T | null,
): T | null {
    if (!history || !metrics || rows.filter((r) => r.daily_return != null).length !== history.daily_returns.length ||
        metrics.n_observations !== history.daily_returns.length || metrics.cumulative_return == null ||
        !Number.isFinite(metrics.cumulative_return)) return null;
    const cumulative = history.daily_returns.reduce((wealth, r) => wealth * (1 + r), 1) - 1;
    return Math.abs(cumulative - metrics.cumulative_return) <= 1e-7 ? metrics : null;
}
