import { isPlaceholderThesisText } from './thesis-placeholder';

/** ThesisApprovalService maps approve to ThesisVersion.status = published.
 *  "approved" is an approval-section state; "final" is not publication. */
export function thesisIsPublic(status: string | null | undefined): boolean {
    return status === 'published';
}

/**
 * Una sola verdad de retención: el backend retiene el payload (resumen
 * archivado, invalidación/narrativa anuladas) y lo declara en
 * `valuation_withheld_reason` / `margin_of_safety_status`. La ficha no
 * puede pintar a la vez «borrador en revisión», «datos insuficientes» y
 * el aviso de archivo como si fueran tres estados distintos.
 */
export function thesisIsWithheld(thesis: {
    valuation_withheld_reason?: string | null;
    margin_of_safety_status?: string | null;
} | null | undefined): boolean {
    return Boolean(thesis?.valuation_withheld_reason) ||
        thesis?.margin_of_safety_status === 'withheld';
}

/**
 * Elegibilidad de «Aprobar tesis», espejo del backend
 * (thesis_approval_service._assert_approvable): mismos estados aprobables,
 * mismos estados que nunca se publican y mismo mínimo de contenido. La UI
 * no puede ofrecer una acción que el backend va a rechazar con 409: tesis
 * vacía/bloqueada/no publicable queda deshabilitada con su motivo.
 */
export type ThesisContentState = 'present' | 'empty' | 'unknown';

export type ThesisApproveBlockReason =
    | 'already_published'
    | 'insufficient_data'
    | 'draft_failed_audit'
    | 'not_approvable_status'
    | 'empty_content'
    | 'withheld'
    | 'inferred_inputs'
    | 'valuation_not_publishable'
    | 'missing_inputs'
    | 'evidence_degraded';

/** Estados que el backend acepta publicar (APPROVABLE_STATUSES sin published). */
const APPROVABLE_STATUSES = new Set(['draft', 'final', 'changes_requested', 'quema_de_caja']);

/** Mínimo de caracteres con contenido real; mismo criterio que el backend. */
const MIN_MEANINGFUL_CHARS = 20;

const PLACEHOLDER_PARAGRAPHS = /^(?:sin (?:datos|resumen)|no (?:data|summary)|n\/d)$/;

function meaningfulChars(text: string | null | undefined): number {
    if (!text) return 0;
    // Unidades de contenido: cada párrafo, encabezado o viñeta se juzga por
    // separado. Un placeholder largo («Tesis provisional: pendiente de
    // completar el análisis…») no suma caracteres publicables aunque supere
    // el mínimo, y tampoco tapa el contenido real de las demás unidades.
    const units: string[] = [];
    let prose: string[] = [];
    const flush = () => {
        if (prose.length) units.push(prose.join(' '));
        prose = [];
    };
    for (const rawLine of text.split('\n')) {
        const line = rawLine.trim();
        if (!line) {
            flush();
        } else if (/^#{1,6}\s+/.test(line) || /^(?:[-*+]|\d+[.)])\s+/.test(line)) {
            flush();
            units.push(line.replace(/^#{1,6}\s+/, '').trim());
        } else {
            prose.push(line);
        }
    }
    flush();
    return units.reduce((total, unit) => {
        // El aviso de tesis archivada sustituye al contenido retenido: no es
        // una tesis publicable aunque el texto del aviso sea largo.
        if (/^(tesis archivada|archived thesis)\b/i.test(unit)) return total;
        if (PLACEHOLDER_PARAGRAPHS.test(unit.toLowerCase().replace(/[.\s]+$/, ''))) return total;
        if (isPlaceholderThesisText(unit)) return total;
        return total + unit.length;
    }, 0);
}

export function thesisContentState(
    thesis: {
        executive_summary?: string | null;
        thesis_markdown?: string | null;
        narrative_sections?: { titulo?: string; parrafos?: string[] }[] | null;
    } | null | undefined,
): ThesisContentState {
    if (!thesis) return 'unknown';
    if (meaningfulChars(thesis.executive_summary) >= MIN_MEANINGFUL_CHARS) return 'present';
    if (meaningfulChars(thesis.thesis_markdown) >= MIN_MEANINGFUL_CHARS) return 'present';
    const narrativeChars = (thesis.narrative_sections ?? [])
        .filter((section) => section.titulo !== 'Salvedad')
        .reduce(
            (total, section) =>
                total + (section.parrafos ?? []).reduce((sum, p) => sum + meaningfulChars(p), 0),
            0,
        );
    return narrativeChars >= MIN_MEANINGFUL_CHARS ? 'present' : 'empty';
}

/**
 * Espejo de `valuation_uses_inferred_inputs` (backend): un input inferido
 * retiene la valoración salvo una tasa (WACC/crecimiento terminal)
 * documentada con base y fuentes https. Sin esta señal la ficha ofrecía
 * «Aprobar» sobre una tesis que el backend rechaza con 409.
 */
const DOCUMENTED_RATE_INFERENCES = new Set(['wacc', 'terminal_growth']);

function isDocumentedRateInference(item: unknown): boolean {
    if (!item || typeof item !== 'object') return false;
    const record = item as Record<string, unknown>;
    if (typeof record.input_key !== 'string' || !DOCUMENTED_RATE_INFERENCES.has(record.input_key)) return false;
    if (typeof record.value !== 'number' || !Number.isFinite(record.value)) return false;
    if (typeof record.base_inferencia !== 'string' || record.base_inferencia.trim().length < 20) return false;
    const urls = record.urls_inferencia;
    return Array.isArray(urls) && urls.length > 0 &&
        urls.every((url) => typeof url === 'string' && url.startsWith('https://'));
}

export function thesisUsesInferredInputs(
    valuationBasis: { inferred_inputs_used?: unknown } | null | undefined,
): boolean {
    const used = valuationBasis?.inferred_inputs_used;
    if (!Array.isArray(used) || used.length === 0) return false;
    return used.some((item) => !isDocumentedRateInference(item));
}

export function thesisApproveBlockReason(input: {
    status?: string | null;
    contentState?: ThesisContentState;
    withheld?: boolean;
    /** Inputs inferidos que retienen la valoración (puerta backend). */
    inferredInputs?: boolean;
    /** Valoración publicable de la versión/modelo; `false` veta, `null` = sin señal. */
    valuationPublishable?: boolean | null;
    /** Inputs del modelo aún pendientes; >0 veta. */
    missingInputs?: number;
    /** Búsqueda documental incompleta: evidencia sin verificar. */
    evidenceDegraded?: boolean;
    /** Rating del motor: `blocked`/`insufficient_data` no es publicable. */
    rating?: string | null;
}): ThesisApproveBlockReason | null {
    const {
        status, contentState = 'unknown', withheld = false,
        inferredInputs = false, valuationPublishable = null,
        missingInputs = 0, evidenceDegraded = false, rating = null,
    } = input;
    if (status === 'published') return 'already_published';
    if (status === 'insufficient_data') return 'insufficient_data';
    if (status === 'draft_failed_audit') return 'draft_failed_audit';
    // Un estado presente que no es aprobable (bloqueado/desconocido) nunca
    // se ofrece: el backend lo rechaza. Sin estado (null) se conserva el
    // criterio histórico y manda la puerta de versión del botón.
    if (status && !APPROVABLE_STATUSES.has(status)) return 'not_approvable_status';
    if (withheld) return 'withheld';
    if (inferredInputs) return 'inferred_inputs';
    // quema_de_caja es un veredicto veraz sin rango de valoración: que la
    // valoración no sea publicable o falten inputs del modelo no lo veta
    // (mismo criterio que el backend). El resto de bloqueos sí aplican.
    const cashBurnVerdict = status === 'quema_de_caja';
    if (!cashBurnVerdict && (valuationPublishable === false || rating === 'blocked' || rating === 'insufficient_data')) {
        return 'valuation_not_publishable';
    }
    if (!cashBurnVerdict && missingInputs > 0) return 'missing_inputs';
    if (evidenceDegraded) return 'evidence_degraded';
    // Sin contenido real verificado no se aprueba ni se rechaza: 'empty' es
    // placeholder/vacío y 'unknown' es que nadie comprobó el contenido de
    // la versión mostrada. Fail-closed, igual que la puerta del backend.
    if (contentState !== 'present') return 'empty_content';
    return null;
}
