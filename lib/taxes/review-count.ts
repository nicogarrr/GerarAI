import type { DataRecord } from '@/components/data/RecordViews';

/**
 * Nº de casos de revisión manual del ejercicio: la MISMA composición que la
 * cola del asistente (`build_review_queue` en tax_assistant_service.py), para
 * que la tarjeta de preparación, el paso del asistente y el detalle digan el
 * mismo número. Antes la tarjeta solo contaba doble imposición (1) mientras
 * la cola listaba 3 casos del mismo informe.
 *
 * Composición: marcas del resumen por ticker (ventas sin cobertura, coste
 * desconocido, lote cancelado, sin tipo de cambio, caja ambigua, split
 * pendiente, divisa mixta) + compras a coste 0 + movimientos duplicados +
 * filas sin clasificar + revisiones de doble imposición e intereses.
 * Las filas de caja inconsistentes no suman aparte: son las mismas filas
 * que ya marca `ambiguous_cash`.
 */
export function manualReviewCount(
    summary: DataRecord,
    filing: DataRecord | null,
): number {
    const len = (value: unknown): number => (Array.isArray(value) ? value.length : 0);
    const tickerFlags = [
        'over_sell', 'cost_unknown', 'cancelled_lot', 'missing_fx',
        'ambiguous_cash', 'pending_split', 'mixed_currency',
    ].reduce((total, key) => total + len(summary[key]), 0);
    const dt = (filing?.double_taxation && typeof filing.double_taxation === 'object'
        ? filing.double_taxation
        : {}) as DataRecord;
    const intereses = (filing?.intereses && typeof filing.intereses === 'object'
        ? filing.intereses
        : {}) as DataRecord;
    return tickerFlags
        + len(summary.zero_cost_buys)
        + len(summary.duplicate_movements)
        + len(summary.unclassified_rows)
        + len(dt.manual_review)
        + len(intereses.manual_review);
}
