// @ts-expect-error Node strip-types requires the explicit TS extension.
import { thesisIsPublic } from './thesis-publication.ts';
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { isCashBurn } from './cash-burn.ts';
// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { t as esT, type TranslationKey, type TranslationVars } from '../i18n/t.ts';

/** Traductor del idioma elegido; por defecto el español de referencia. */
type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;

export const NOT_VALUABLE = 'No valorable / falta evidencia';
/** Veredicto, no hueco: la empresa quema caja y el motor no publica rango. */
export const CASH_BURN_VERDICT = 'cash_burn_verdict';

export type ResearchValuabilitySnapshot = {
  latest_thesis?: { status: string; rating?: string | null } | null;
  model_summary?: { status: string; publishable: boolean } | null;
  valuation_summary: { status: string };
};

const BLOCKED_LAYER_STATUSES = new Set(['insufficient_data', 'blocked', 'preview_only']);
const NO_VALUATION_STATUSES = new Set(['', 'missing', 'empty', 'not_generated']);
// 'final' es el estado persistido de una valoración publicable
// (valuation_service.persist_output: final si publishable, draft si no);
// sin él el índice decía «valoración no publicable» de empresas que la
// ficha sí publica, y retenía su margen.
const PUBLISHED_VALUATION_STATUSES = new Set(['ok', 'partial', 'final']);
/** Estados que vetan aunque el flag diga publicable: no hay cifra que publicar. */
const HARD_BLOCKED_STATUSES = new Set([...BLOCKED_LAYER_STATUSES, ...NO_VALUATION_STATUSES]);

/**
 * Regla ÚNICA de valoración publicable en la ficha (auditoría MSFT
 * 15-dic-2026, 5ab72dc7): la cabecera leía solo el flag («Modelo
 * publicable») y la vista de valoración exigía además estado ok/partial
 * («no publicable») para la MISMA empresa. Una sola decisión:
 * - flag `false` veta siempre;
 * - estado duro (blocked/insufficient_data/preview_only/sin generar) veta
 *   aunque el flag venga a true (flag rancio);
 * - flag `true` con cualquier otro estado (partial, stale, degradado o
 *   sin estado) publica: es la decisión del backend y todas las
 *   superficies la leen igual;
 * - sin flag, solo publica estado ok/partial/final.
 * Toda superficie decide con esta función (o `modelIsPublishable`), nunca
 * con `model.publishable` crudo ni con su propio `status !== 'ok'`.
 */
export function valuationIsPublishable(
  status: string | null | undefined,
  publishable?: boolean | null,
): boolean {
  if (publishable === false) return false;
  const normalized = (status ?? '').trim().toLowerCase();
  if (HARD_BLOCKED_STATUSES.has(normalized) && normalized !== '') return false;
  if (publishable === true) return true;
  return PUBLISHED_VALUATION_STATUSES.has(normalized);
}

/** La misma regla para el resumen del modelo (`model_summary` o modelo completo). */
export function modelIsPublishable(
  model: { status?: string | null; publishable?: boolean | null } | null | undefined,
): boolean {
  return !!model && valuationIsPublishable(model.status, model.publishable);
}

/** Coverage counts stored layers. It never establishes valuation quality. */
export function researchValuability(snapshot: ResearchValuabilitySnapshot): string {
  const thesis = snapshot.latest_thesis;
  const model = snapshot.model_summary;
  if (isCashBurn(thesis?.status) || isCashBurn(snapshot.valuation_summary?.status)) return CASH_BURN_VERDICT;
  // 'missing_mandatory_drivers' ya no bloquea (27/10/2026): un KPI operativo sin
  // dato se declara «sin dato (motivo)» y no impide valorar con los inputs centrales.
  if (!thesis || !model || BLOCKED_LAYER_STATUSES.has(thesis.status) || BLOCKED_LAYER_STATUSES.has(model.status) ||
      BLOCKED_LAYER_STATUSES.has(snapshot.valuation_summary.status) || !modelIsPublishable(model)) {
    return NOT_VALUABLE;
  }
  return 'Revisar tesis y supuestos';
}

/**
 * Motivo exacto por el que una empresa no tiene una valoración publicable.
 *
 * No sustituye a `researchValuability` (la ficha conserva su semántica): el
 * índice necesita distinguir «no hay tesis» de «la tesis no está publicada».
 * `valuable` exige tesis publicada (`thesisIsPublic`), modelo publicable y una
 * valoración `ok`/`partial`; cualquier otro estado se declara con su motivo.
 */
export type ResearchValuabilityReason =
  | 'valuable'
  | 'cash_burn'
  | 'no_thesis'
  | 'thesis_not_published'
  | 'thesis_not_publishable'
  | 'no_model'
  | 'model_not_publishable'
  | 'no_valuation'
  | 'valuation_not_publishable';

export type ResearchNotValuableReason = Exclude<ResearchValuabilityReason, 'valuable'>;

// Borradores que una revisión humana puede publicar tal cual si el resto
// de la puerta pasa. Cualquier otro estado sin publicar (datos
// insuficientes, auditoría fallida, archivada, desconocido) no se arregla
// aprobando: hay que regenerar o completar datos.
const REVIEWABLE_THESIS_STATUSES = new Set(['draft', 'final', 'approved', 'review', 'changes_requested']);

export function researchValuabilityReason(snapshot: ResearchValuabilitySnapshot): ResearchValuabilityReason {
  const thesis = snapshot.latest_thesis;
  if (isCashBurn(thesis?.status) || isCashBurn(snapshot.valuation_summary?.status)) return 'cash_burn';
  if (!thesis) return 'no_thesis';
  // El bloqueo real manda sobre «sin publicar»: antes un borrador con el
  // modelo no publicable se contaba como «tesis sin publicar» (14 de 20),
  // como si bastara aprobarla, cuando aprobarla no daría valor justo
  // publicable. «Sin publicar» queda solo para el borrador listo de
  // revisar: modelo y valoración ya pasan la puerta.
  const model = snapshot.model_summary;
  if (!model) return 'no_model';
  if (!modelIsPublishable(model)) return 'model_not_publishable';
  const valuationStatus = (snapshot.valuation_summary?.status ?? '').trim().toLowerCase();
  if (NO_VALUATION_STATUSES.has(valuationStatus)) return 'no_valuation';
  if (!valuationIsPublishable(valuationStatus)) return 'valuation_not_publishable';
  if (!thesisIsPublic(thesis.status)) {
    return REVIEWABLE_THESIS_STATUSES.has((thesis.status ?? '').trim().toLowerCase())
      ? 'thesis_not_published'
      : 'thesis_not_publishable';
  }
  return 'valuable';
}

/** Texto visible del motivo exacto en el idioma elegido. */
export function researchValuabilityReasonLabel(reason: ResearchNotValuableReason, ti: TiFn = esT): string {
  switch (reason) {
    case 'cash_burn': return ti('research.valuability.cashBurn');
    case 'no_thesis': return ti('research.valuability.noThesis');
    case 'thesis_not_published': return ti('research.valuability.thesisNotPublished');
    case 'thesis_not_publishable': return ti('research.valuability.thesisNotPublishable');
    case 'no_model': return ti('research.valuability.noModel');
    case 'model_not_publishable': return ti('research.valuability.modelNotPublishable');
    case 'no_valuation': return ti('research.valuability.noValuation');
    case 'valuation_not_publishable': return ti('research.valuability.valuationNotPublishable');
  }
}

/** Texto visible del aviso de valorabilidad en el idioma elegido. */
export function researchValuabilityLabel(value: string, ti: TiFn = esT): string {
  if (value === NOT_VALUABLE) return ti('research.valuability.notValuable');
  if (value === CASH_BURN_VERDICT) return ti('research.valuability.cashBurn');
  if (value === 'Revisar tesis y supuestos') return ti('research.valuability.review');
  return value;
}

/** A forecast condition is not evidence that the condition was met. */
export function modelConditionState(item: {
  id: string; value: number | null; comparison?: number | null; status: string;
}, hasWaccSource: boolean, ti: TiFn = esT): string {
  if (item.status === 'out_of_bounds') return ti('research.condState.outOfRange');
  if (item.id === 'roic_above_wacc' && (!hasWaccSource || item.comparison == null || !Number.isFinite(item.comparison))) {
    return ti('research.condState.waccMissing');
  }
  if (item.id === 'fcf_margin' && item.value != null && item.value < -1) {
    return ti('research.condState.fcfOutOfRange');
  }
  if (item.value == null || !Number.isFinite(item.value) || item.status.startsWith('blocked')) {
    return ti('research.condState.noEvidence');
  }
  return ti('research.condState.toVerify');
}

/** Ratings del motor de tesis que son un veredicto de valoración. */
const VALUATION_VERDICTS = new Set(['attractive', 'expensive', 'fair', 'cheap', 'incomplete_price']);

/** Un veredicto de valoración (atractiva/cara) no puede convivir con un estado
 *  «no valorable»: si la valoración no es válida, el veredicto se omite
 *  (null). Y ningún rating luce badge fuera de una tesis pública: un borrador
 *  con valoración parcial (p. ej. respaldo orientativo por múltiplos, no
 *  publicable) pintaría un veredicto sin la etiqueta «orientativo» que el
 *  texto sí lleva. */
export function visibleThesisRating(
  rating: string | null | undefined,
  snapshot: Parameters<typeof researchValuability>[0],
): string | null {
  if (!rating) return null;
  const status = snapshot.latest_thesis?.status;
  if (!thesisIsPublic(status)) return null;
  return visiblePublishedThesisRating(rating, snapshot);
}

/** Igual que `visibleThesisRating`, para una versión que YA está publicada.
 *  La página del documento no depende del estado de `latest_thesis` (puede
 *  haber un borrador más nuevo), pero un veredicto de valoración sigue
 *  prohibido si la valoración no es publicable. */
export function visiblePublishedThesisRating(
  rating: string | null | undefined,
  snapshot: Parameters<typeof researchValuability>[0],
): string | null {
  if (!rating) return null;
  if (VALUATION_VERDICTS.has(rating) && researchValuability(snapshot) === NOT_VALUABLE) return null;
  return rating;
}
