/**
 * Métricas del índice /research extraídas del snapshot ya pedido en lote.
 * Funciones puras: una cifra ausente o con convención desconocida degrada a
 * null (la tarjeta pinta N/D), nunca a cero ni a un margen inventado.
 */
// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { visibleThesisRating, type ResearchValuabilitySnapshot } from './coverage-state.ts';

type MarginSource = {
  margin_of_safety?: string | number | null;
  margin_of_safety_status?: string | null;
};

export type ResearchIndexSnapshot = ResearchValuabilitySnapshot & {
  latest_thesis?: (NonNullable<ResearchValuabilitySnapshot['latest_thesis']> & MarginSource) | null;
  valuation_summary: ResearchValuabilitySnapshot['valuation_summary'] & MarginSource;
  research_health?: { score?: number | null } | null;
};

export type ResearchMargin = {
  /** (V - P) / V, ratio 0..1 (puede ser negativo si el precio supera el valor). */
  value: number;
  /** true = convención conocida pero tesis aún no publicada como final. */
  indicative: boolean;
};

const KNOWN_MARGIN_STATUSES = new Set(['verified', 'indicative']);

function finiteNumber(raw: string | number | null | undefined): number | null {
  if (raw === null || raw === undefined || raw === '') return null;
  const value = typeof raw === 'number' ? raw : Number(raw);
  return Number.isFinite(value) ? value : null;
}

/**
 * Margen de valoración con convención verificada o indicativa. Un
 * `unknown_convention`, `missing` o `withheld` no se usa: la fórmula no es
 * comparable o el dato está retenido.
 */
export function researchIndexMargin(snapshot: ResearchIndexSnapshot): ResearchMargin | null {
  const sources: Array<MarginSource | null | undefined> = [
    snapshot.latest_thesis,
    snapshot.valuation_summary,
  ];
  for (const source of sources) {
    const value = finiteNumber(source?.margin_of_safety);
    const status = source?.margin_of_safety_status;
    if (value === null || !status || !KNOWN_MARGIN_STATUSES.has(status)) continue;
    return { value, indicative: status === 'indicative' };
  }
  return null;
}

/** Cobertura declarada por el backend; null si no hay score legible. */
export function researchIndexCoverage(snapshot: ResearchIndexSnapshot): number | null {
  const score = snapshot.research_health?.score;
  return typeof score === 'number' && Number.isFinite(score) ? score : null;
}

/**
 * Rating visible: la misma regla que la ficha (tesis publicada y veredictos de
 * valoración solo con valoración publicable). Sin rating visible -> null.
 */
export function researchIndexRating(snapshot: ResearchIndexSnapshot): string | null {
  return visibleThesisRating(snapshot.latest_thesis?.rating ?? null, snapshot);
}
