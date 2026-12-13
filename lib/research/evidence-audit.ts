/**
 * Auditoría de evidencia IA (Prioridad 1): cuatro piezas puras, sin red ni
 * i18n (devuelven códigos; la UI traduce). Reglas de la casa:
 *  - La evidencia en contra nunca se esconde tras un neto positivo.
 *  - Trazabilidad fail-closed: lo que no viene registrado se declara
 *    ausente; nunca se infiere periodo/divisa/fecha de la cita ni se
 *    sustituye la fecha del documento por la de registro.
 *  - Calibración honesta: con muestra pequeña no se afirma una tasa.
 *  - Resumen diario: solo cambios que pueden cambiar una decisión; si no
 *    hay ninguno, silencio (lista vacía), no ruido.
 */

// ---------------------------------------------------------------------------
// 1. Análisis contradictorio de la evidencia de una afirmación
// ---------------------------------------------------------------------------

export type EvidenceRelation =
  | 'supports'
  | 'contradicts'
  | 'supersedes'
  | 'context'
  | 'uncertain';

export type AuditableEvidence = {
  id: number;
  evidence_type: string;
  /** Confianza 0..1 (number o string decimal del backend). */
  confidence: number | string;
  /** Nivel de fuente persistido: official/primary/secondary/... */
  source_tier: string;
  quote?: string | null;
  created_at: string;
};

/** Peso por nivel de fuente. Desconocido = secundario, nunca oficial. */
const TIER_WEIGHT: Record<string, number> = {
  official: 1,
  oficial: 1,
  primary: 0.9,
  primaria: 0.9,
  regulator: 1,
  filing: 1,
  secondary: 0.5,
  secundaria: 0.5,
  press: 0.4,
  prensa: 0.4,
  social: 0.15,
  unknown: 0.3,
};

export function tierWeight(tier: string | null | undefined): number {
  return TIER_WEIGHT[(tier ?? '').trim().toLowerCase()] ?? 0.3;
}

export function isOfficialTier(tier: string | null | undefined): boolean {
  return tierWeight(tier) >= 0.9;
}

function confidenceOf(value: number | string): number {
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : 0;
}

export type ClaimVerdict =
  | 'sin_evidencia'
  | 'corroborada'
  | 'contestada'
  | 'contradicha'
  | 'incierta';

export type ClaimEvidenceAudit = {
  verdict: ClaimVerdict;
  counts: Record<EvidenceRelation | 'unknown', number>;
  /** Peso acumulado a favor / en contra (nivel × confianza). */
  supportWeight: number;
  againstWeight: number;
  /** La pieza en contra más fuerte, para enseñarla primero. */
  strongestAgainst: AuditableEvidence | null;
  /** Hay contradicción oficial: exige revisión aunque el neto sea positivo. */
  hasOfficialContradiction: boolean;
  /** Sin cita literal en alguna pieza que decide el veredicto. */
  decisiveWithoutQuote: boolean;
};

/**
 * Balance contradictorio de una afirmación. Una contradicción oficial con
 * peso >= el respaldo la deja «contradicha»; cualquier contra material
 * (>= 25 % del respaldo, u oficial) la deja «contestada»: jamás se pinta
 * «corroborada» escondiendo evidencia en contra.
 */
export function auditClaimEvidence(evidence: AuditableEvidence[]): ClaimEvidenceAudit {
  const counts: ClaimEvidenceAudit['counts'] = {
    supports: 0, contradicts: 0, supersedes: 0, context: 0, uncertain: 0, unknown: 0,
  };
  let supportWeight = 0;
  let againstWeight = 0;
  let strongestAgainst: AuditableEvidence | null = null;
  let strongestAgainstWeight = -1;
  let hasOfficialContradiction = false;
  let decisiveWithoutQuote = false;

  for (const item of evidence) {
    const relation = (Object.hasOwn(counts, item.evidence_type)
      ? item.evidence_type
      : 'unknown') as keyof typeof counts;
    counts[relation] += 1;
    const weight = tierWeight(item.source_tier) * confidenceOf(item.confidence);
    if (relation === 'supports') {
      supportWeight += weight;
      if (!item.quote?.trim()) decisiveWithoutQuote = true;
    } else if (relation === 'contradicts' || relation === 'supersedes') {
      againstWeight += weight;
      if (isOfficialTier(item.source_tier)) hasOfficialContradiction = true;
      if (weight > strongestAgainstWeight) {
        strongestAgainstWeight = weight;
        strongestAgainst = item;
      }
      if (!item.quote?.trim()) decisiveWithoutQuote = true;
    }
  }

  let verdict: ClaimVerdict;
  if (evidence.length === 0) verdict = 'sin_evidencia';
  else if (againstWeight > 0 && againstWeight >= supportWeight) verdict = 'contradicha';
  else if (
    againstWeight > 0 &&
    (hasOfficialContradiction || againstWeight >= 0.25 * supportWeight)
  ) verdict = 'contestada';
  else if (supportWeight > 0) verdict = 'corroborada';
  else verdict = 'incierta';

  return {
    verdict,
    counts,
    supportWeight: round3(supportWeight),
    againstWeight: round3(againstWeight),
    strongestAgainst,
    hasOfficialContradiction,
    decisiveWithoutQuote,
  };
}

// ---------------------------------------------------------------------------
// 2. Trazabilidad por afirmación: documento/fecha/periodo/divisa/fuente
// ---------------------------------------------------------------------------

export type TraceableEvidence = AuditableEvidence & {
  document_id?: number | null;
  document_title?: string | null;
  /** Fecha de publicación del documento, NO la de registro (created_at). */
  document_published_at?: string | null;
  /** Periodo al que se refiere la cifra (p. ej. «2026-Q3», «FY2025»). */
  period?: string | null;
  /** Divisa de la cifra (ISO 4217), solo si viene registrada. */
  currency?: string | null;
  source_url?: string | null;
};

export type TraceField = 'documento' | 'fecha_documento' | 'periodo' | 'divisa' | 'fuente' | 'cita';

export type EvidenceTrace = {
  evidenceId: number;
  present: TraceField[];
  missing: TraceField[];
  /** Completa solo con los seis campos; parcial se declara parcial. */
  complete: boolean;
};

function validDate(value: string | null | undefined): boolean {
  return !!value && !Number.isNaN(Date.parse(value));
}

export function traceEvidence(item: TraceableEvidence): EvidenceTrace {
  const checks: Array<[TraceField, boolean]> = [
    ['documento', item.document_id != null || !!item.document_title?.trim()],
    ['fecha_documento', validDate(item.document_published_at)],
    ['periodo', !!item.period?.trim()],
    ['divisa', /^[A-Z]{3}$/.test((item.currency ?? '').trim().toUpperCase())],
    ['fuente', !!item.source_url?.trim() && /^https?:\/\//i.test(item.source_url.trim())],
    ['cita', !!item.quote?.trim()],
  ];
  const present = checks.filter(([, ok]) => ok).map(([f]) => f);
  const missing = checks.filter(([, ok]) => !ok).map(([f]) => f);
  return { evidenceId: item.id, present, missing, complete: missing.length === 0 };
}

export type ClaimTraceability = {
  /** Campos que faltan en TODAS las piezas (hueco real de la afirmación). */
  missingEverywhere: TraceField[];
  /** Alguna pieza con trazabilidad completa. */
  hasCompletePiece: boolean;
  pieces: EvidenceTrace[];
};

export function traceClaim(evidence: TraceableEvidence[]): ClaimTraceability {
  const pieces = evidence.map(traceEvidence);
  const fields: TraceField[] = ['documento', 'fecha_documento', 'periodo', 'divisa', 'fuente', 'cita'];
  return {
    missingEverywhere: evidence.length === 0
      ? fields
      : fields.filter((f) => pieces.every((p) => p.missing.includes(f))),
    hasCompletePiece: pieces.some((p) => p.complete),
    pieces,
  };
}

// ---------------------------------------------------------------------------
// 3. Evaluación histórica de la IA: aciertos/errores/calibración por horizonte
// ---------------------------------------------------------------------------

export type Horizon = 'intradia' | 'corto' | 'medio' | 'largo';

export function horizonOf(days: number): Horizon {
  if (days < 1) return 'intradia';
  if (days <= 30) return 'corto';
  if (days <= 180) return 'medio';
  return 'largo';
}

export type AiPredictionRecord = {
  id: string;
  ticker: string;
  /** Horizonte declarado en días (intradía < 1). */
  horizonDays: number;
  /** Probabilidad asignada al resultado previsto, 0..1; null si no se dio. */
  probability: number | null;
  /** true = acierto, false = error, null = aún no madura (no cuenta). */
  outcome: boolean | null;
  /** Error de magnitud opcional (p. ej. |valor estimado − real| / real). */
  magnitudeError?: number | null;
};

/** Muestra mínima para afirmar una tasa/calibración sin engañar. */
export const MIN_CALIBRATION_SAMPLE = 20;

export type HorizonEvaluation = {
  horizon: Horizon;
  matured: number;
  pending: number;
  hits: number;
  misses: number;
  /** null con muestra insuficiente: se enseña n, no una tasa inventada. */
  hitRate: number | null;
  /** Brier medio (0 perfecto, 0,25 = moneda al aire al 50 %). */
  brier: number | null;
  /** Error de calibración esperado (ECE) sobre cubos de probabilidad. */
  calibrationError: number | null;
  medianMagnitudeError: number | null;
  sampleSufficient: boolean;
  /** Errores más graves (mayor probabilidad asignada y fallo), para rendir cuentas. */
  worstMisses: AiPredictionRecord[];
};

function median(values: number[]): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export function evaluateAiHistory(records: AiPredictionRecord[]): HorizonEvaluation[] {
  const horizons: Horizon[] = ['intradia', 'corto', 'medio', 'largo'];
  return horizons.map((horizon) => {
    const rows = records.filter((r) => horizonOf(r.horizonDays) === horizon);
    const maturedRows = rows.filter((r) => r.outcome !== null);
    const hits = maturedRows.filter((r) => r.outcome).length;
    const misses = maturedRows.length - hits;
    const sufficient = maturedRows.length >= MIN_CALIBRATION_SAMPLE;

    const withProb = maturedRows.filter(
      (r) => r.probability !== null && r.probability >= 0 && r.probability <= 1,
    );
    const brier = sufficient && withProb.length >= MIN_CALIBRATION_SAMPLE
      ? round3(withProb.reduce((sum, r) => sum + (r.probability! - (r.outcome ? 1 : 0)) ** 2, 0) / withProb.length)
      : null;

    let calibrationError: number | null = null;
    if (brier !== null) {
      // Cubos [0,0.5) [0.5,0.7) [0.7,0.85) [0.85,1]: |prob media − frecuencia| ponderado.
      const edges = [0, 0.5, 0.7, 0.85, 1.0001];
      let ece = 0;
      for (let i = 0; i < edges.length - 1; i += 1) {
        const bucket = withProb.filter((r) => r.probability! >= edges[i] && r.probability! < edges[i + 1]);
        if (!bucket.length) continue;
        const meanProb = bucket.reduce((s, r) => s + r.probability!, 0) / bucket.length;
        const freq = bucket.filter((r) => r.outcome).length / bucket.length;
        ece += (bucket.length / withProb.length) * Math.abs(meanProb - freq);
      }
      calibrationError = round3(ece);
    }

    return {
      horizon,
      matured: maturedRows.length,
      pending: rows.length - maturedRows.length,
      hits,
      misses,
      hitRate: sufficient ? round3(hits / maturedRows.length) : null,
      brier,
      calibrationError,
      medianMagnitudeError: (() => {
        const errs = maturedRows
          .map((r) => r.magnitudeError)
          .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
        const med = median(errs);
        return med === null ? null : round3(med);
      })(),
      sampleSufficient: sufficient,
      worstMisses: maturedRows
        .filter((r) => !r.outcome)
        .sort((a, b) => (b.probability ?? 0) - (a.probability ?? 0))
        .slice(0, 5),
    };
  });
}

// ---------------------------------------------------------------------------
// 4. Resumen diario personalizado: solo cambios que afectan a la decisión
// ---------------------------------------------------------------------------

export type DecisionChangeKind =
  | 'tesis_invalidada'
  | 'contradiccion_oficial'
  | 'supuesto_clave_cambia'
  | 'valoracion_cruza_umbral'
  | 'cuello_botella_cambia'
  | 'peso_posicion_cambia'
  | 'noticia_sin_impacto'
  | 'precio_sin_cruce'
  | 'ruido';

const DECISION_KINDS = new Set<DecisionChangeKind>([
  'tesis_invalidada',
  'contradiccion_oficial',
  'supuesto_clave_cambia',
  'valoracion_cruza_umbral',
  'cuello_botella_cambia',
  'peso_posicion_cambia',
]);

export type DecisionChange = {
  id: string;
  ticker: string;
  kind: DecisionChangeKind;
  /** Materialidad 0..10 persistida; por debajo del umbral no entra. */
  materiality: number;
  /** Clave de la evidencia que lo origina: misma evidencia = un solo aviso. */
  evidenceKey: string;
  createdAt: string;
  headline: string;
};

export type DailyDigest = {
  items: DecisionChange[];
  /** true = nada que afecte a tu decisión hoy; no enviar resumen. */
  silent: boolean;
  /** Descartados por no afectar a la decisión / duplicados / fuera de tu universo. */
  dropped: number;
};

/**
 * Filtra el día a lo que puede cambiar una decisión del usuario: solo su
 * universo (cartera + seguimiento), solo tipos decisivos, materialidad
 * mínima y una vez por evidencia. Sin nada decisivo: silencio.
 */
export function dailyDecisionDigest(
  changes: DecisionChange[],
  universe: Iterable<string>,
  options: { minMateriality?: number; maxItems?: number } = {},
): DailyDigest {
  const minMateriality = options.minMateriality ?? 5;
  const maxItems = options.maxItems ?? 10;
  const mine = new Set([...universe].map((t) => t.trim().toUpperCase()));
  const seenEvidence = new Set<string>();
  const items: DecisionChange[] = [];
  let dropped = 0;

  const ordered = [...changes].sort(
    (a, b) => b.materiality - a.materiality || b.createdAt.localeCompare(a.createdAt),
  );
  for (const change of ordered) {
    const decisive =
      DECISION_KINDS.has(change.kind) &&
      change.materiality >= minMateriality &&
      mine.has(change.ticker.trim().toUpperCase()) &&
      !seenEvidence.has(change.evidenceKey);
    if (!decisive) {
      dropped += 1;
      continue;
    }
    seenEvidence.add(change.evidenceKey);
    if (items.length < maxItems) items.push(change);
    else dropped += 1;
  }
  return { items, silent: items.length === 0, dropped };
}

function round3(n: number): number {
  return Math.round(n * 1000) / 1000;
}
