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
  /** (V - P) / V dentro de la banda plausible 0,2x-5x (margen -400 %..+80 %);
   *  es el valor para ORDENAR, no el que se pinta si pasa de -100 %. */
  value: number;
  /** Valor a pintar: acotado a -100 % («≤ -100 %») como en ficha y watchlist. */
  displayValue: number;
  /** true si displayValue está acotado (margen real < -100 %). */
  capped: boolean;
  /** true = convención conocida pero tesis aún no publicada como final. */
  indicative: boolean;
};

/** Misma banda que plausibleSafetyMargin (lib/research/valuation-summary),
 *  duplicada aquí para no arrastrar i18n a este módulo puro: fuera de
 *  0,2x-5x el margen (CRWV/AMD -776 %) no es señal legible y no se publica. */
const MARGIN_MIN = -4;
const MARGIN_MAX = 0.8;
const MARGIN_DISPLAY_FLOOR = -1;

const KNOWN_MARGIN_STATUSES = new Set(['verified', 'indicative']);

function finiteNumber(raw: string | number | null | undefined): number | null {
  if (raw === null || raw === undefined || raw === '') return null;
  const value = typeof raw === 'number' ? raw : Number(raw);
  return Number.isFinite(value) ? value : null;
}

function plausibleMargin(source: MarginSource | null | undefined): number | null {
  const value = finiteNumber(source?.margin_of_safety);
  const status = source?.margin_of_safety_status;
  if (value === null || !status || !KNOWN_MARGIN_STATUSES.has(status)) return null;
  return value >= MARGIN_MIN * (1 + 1e-9) && value <= MARGIN_MAX * (1 + 1e-9) ? value : null;
}

/** Por qué no se publica un margen que el snapshot sí trae (o no trae). */
export type ResearchMarginWithheld = 'out_of_band' | 'unknown_convention' | 'missing';

/**
 * Motivo de retención del margen cuando `researchIndexMargin` devuelve
 * null: `out_of_band` = hay cifra con convención conocida pero fuera de
 * la banda creíble 0,2x-5x (CRWV/AMD -776 %); la tarjeta lo declara
 * «Margen N/D» con la explicación de la banda en la (i) aunque exista
 * otro motivo de no valorable. `unknown_convention`/`missing` no añaden
 * ruido si ya hay motivo visible. null = el margen sí se publica.
 */
export function researchIndexMarginWithheld(snapshot: ResearchIndexSnapshot): ResearchMarginWithheld | null {
  if (researchIndexMargin(snapshot)) return null;
  let unknownConvention = false;
  for (const source of [snapshot.latest_thesis, snapshot.valuation_summary]) {
    const value = finiteNumber(source?.margin_of_safety);
    if (value === null) continue;
    const status = source?.margin_of_safety_status;
    if (status && KNOWN_MARGIN_STATUSES.has(status)) return 'out_of_band';
    unknownConvention = true;
  }
  return unknownConvention ? 'unknown_convention' : 'missing';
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
    // Una fuente rechazada no invalida el margen plausible de la otra.
    const value = plausibleMargin(source);
    if (value === null) continue;
    return {
      value,
      displayValue: Math.max(value, MARGIN_DISPLAY_FLOOR),
      capped: value < MARGIN_DISPLAY_FLOOR,
      indicative: source?.margin_of_safety_status === 'indicative',
    };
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
const MARGIN_DERIVED_RATINGS = new Set(['attractive', 'expensive', 'cheap', 'fair']);

export function researchIndexRating(snapshot: ResearchIndexSnapshot): string | null {
  const rating = visibleThesisRating(snapshot.latest_thesis?.rating ?? null, snapshot);
  // El rating persistido pertenece a esta tesis. Un margen legible del
  // resumen puede mostrarse, pero no valida un veredicto de otra fuente.
  if (rating && MARGIN_DERIVED_RATINGS.has(rating) && plausibleMargin(snapshot.latest_thesis) === null) return null;
  return rating;
}
