/**
 * Estado `quema_de_caja` del motor de valoración y de la tesis (backend #7107).
 *
 * Es un VEREDICTO con dato reportado, no un hueco de cobertura: la empresa
 * consume caja, el descuento de flujos daría un valor por acción menor que
 * cero y no se publica rango. El front nunca lo trata como «datos
 * insuficientes» ni como «faltan datos».
 */
export const CASH_BURN_STATUS = 'quema_de_caja';

export function isCashBurn(status: string | null | undefined): boolean {
  return status === CASH_BURN_STATUS;
}

export type CashBurnEvidence = {
  /** Texto del veredicto tal como lo emite el motor (español, con la cifra reportada). */
  reason: string | null;
  engine: string | null;
  method: string | null;
  periods: Array<[string, string]>;
  factIds: Array<[string, string | number]>;
};

const text = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value.trim() : null);
const record = (value: unknown): Record<string, unknown> => (value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {});

function periodsOf(value: unknown): Array<[string, string]> {
  return Object.entries(record(value)).filter((entry): entry is [string, string] => typeof entry[1] === 'string' && entry[1].trim() !== '');
}

function factIdsOf(value: unknown): Array<[string, string | number]> {
  return Object.entries(record(value)).filter((entry): entry is [string, string | number] => typeof entry[1] === 'string' || typeof entry[1] === 'number');
}

/** Evidencia de una valoración (ficha): `trace` persistido por el motor. */
export function cashBurnEvidenceFromValuation(valuation: { trace?: unknown }): CashBurnEvidence {
  const trace = record(valuation.trace);
  return {
    reason: text(trace.reason),
    engine: text(trace.engine),
    method: text(trace.method),
    periods: periodsOf(trace.periods),
    factIds: factIdsOf(trace.fact_ids),
  };
}

/** Evidencia de una versión de tesis: firma persistida y resumen (que ES el veredicto del motor). */
export function cashBurnEvidenceFromThesis(thesis: { executive_summary?: string | null; valuation_basis?: unknown }): CashBurnEvidence {
  const signature = record(record(thesis.valuation_basis).insufficient_signature);
  return {
    reason: text(signature.reason) ?? text(thesis.executive_summary),
    engine: text(signature.engine),
    method: text(signature.method),
    periods: [],
    factIds: [],
  };
}
