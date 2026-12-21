/**
 * Citas trazables del chat: del backend (sources) al frontend con
 * localizador estable. Módulo puro (sin 'use server'): las server actions
 * no pueden exportar funciones síncronas.
 */

import type { TranslationKey } from '@/lib/i18n/t';
import type { TranslateFn } from '@/lib/i18n/translate';

/**
 * Enlace interno de una fuente: la cartera, la ficha (con una vista que abra
 * contenido real), el explorador de la biblioteca o el Laboratorio. Nunca otra
 * ruta. `news` NO es vista válida: asView('news') cae en `overview` sin ancla;
 * la vista de noticias es `noticias` (módulo anclado del Resumen).
 */
export function isInternalSourcePath(url: unknown): url is string {
    return typeof url === 'string'
        && (url === '/portfolio'
            || url === '/propicks/estrategias'
            || /^\/research\/[A-Za-z0-9.%_-]+(?:\?view=(?:financials|thesis|noticias|seguimiento|valoracion))?$/.test(url)
            || /^\/knowledge\?document=[1-9][0-9]*$/.test(url));
}

/** Matches only destinations emitted by brain_view_context.py. Unlike legacy
 * sources, no external URLs, library-document routes or research aliases. */
function isAuthorizedViewSourcePath(url: unknown): url is string {
    return typeof url === 'string' && url === url.trim()
        && (url === '/portfolio'
            || url === '/risk'
            || /^\/portfolio\/intelligence\?years=(?:[1-9]|1[0-9]|20)$/.test(url)
            || /^\/research\/(?!ASSISTANT(?:\?|$)|MOAT-RANKING(?:\?|$)|NEWS(?:\?|$)|SOURCES(?:\?|$))[A-Z0-9][A-Z0-9.-]{0,19}(?:\?view=(?:tesis|finanzas|valoracion|seguimiento|fuentes))?$/.test(url));
}

export interface ChatSource {
    type: string;
    id: number | string | null;
    title: string;
    document_id?: number | null;
    knowledge_document_id?: number | null;
    document_chunk_id?: number | null;
    page_number?: number | null;
    chunk_index?: number | null;
    source_type?: string | null;
    [key: string]: unknown;
}

/** Cita trazable: del backend (sources) al frontend con localizador estable. */
export interface ChatCitation {
    chunk_id: number | string | null;
    document: string;
    page: number | null;
    locator: string;
    source_type: string | null;
}

/** Deriva citations[{chunk_id,document,page,locator}] de los sources del backend. */
export function toChatCitations(
    sources: ChatSource[] | undefined | null,
): ChatCitation[] {
    if (!sources) return [];
    const citations: ChatCitation[] = [];
    for (const source of sources) {
        const kind = source.type;
        if (kind === 'document_chunk' || kind === 'rag_chunk' || kind === 'claim_evidence' || kind === 'knowledge_chunk') {
            const chunkId =
                kind === 'claim_evidence'
                    ? (source.document_chunk_id as number | null | undefined) ?? null
                    : source.id;
            const document =
                typeof source.title === 'string' && source.title
                    ? source.title
                    : `Documento ${String(source.document_id ?? '')}`.trim() || 'Documento';
            const page =
                typeof source.page_number === 'number' ? source.page_number : null;
            const locator =
                kind === 'claim_evidence'
                    ? `claim_evidence:${String(source.id)}`
                    : `${kind}:${String(source.id)}`;
            citations.push({
                chunk_id: chunkId,
                document,
                page,
                locator,
                source_type:
                    typeof source.source_type === 'string' ? source.source_type : null,
            });
        }
    }
    return citations;
}


export interface PortfolioChatCitation extends ChatCitation {
    url: string | null;
    library_passage?: { knowledge_document_id: number; chunk_id: number; chunk_index: number };
}

/** Keep only matching SQL coordinates, never a URL supplied by a saved passage.
 * The reader rechecks access, document, chunk and offset against live rows. */
function withLibraryPassage(citation: PortfolioChatCitation, value: unknown): PortfolioChatCitation {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return citation;
    if (!citation.url?.startsWith('/knowledge?document=')) return citation;
    const { knowledge_document_id, chunk_id, chunk_index, retrieval_origin } = value as Record<string, unknown>;
    if (knowledge_document_id == null) return citation; // Legacy, document-only.
    if (typeof knowledge_document_id !== 'number' || !Number.isSafeInteger(knowledge_document_id) || knowledge_document_id < 1
        || citation.url !== `/knowledge?document=${knowledge_document_id}`) return { ...citation, url: null };
    // Only hydrated SQL rows carry two matching numeric chunk IDs. A vector
    // point or graph reference is not interchangeable, even with a similar ID.
    if (retrieval_origin != null || /^(knowledge_rag(_v2)?|graph_?rag)$/i.test(citation.source_type ?? '')
        || typeof chunk_id !== 'number' || !Number.isSafeInteger(chunk_id) || chunk_id < 1
        || typeof chunk_index !== 'number' || !Number.isSafeInteger(chunk_index) || chunk_index < 0
        || citation.chunk_id !== chunk_id || (
            citation.locator !== `knowledge_chunk:${chunk_id}`
            && !(citation.source_type === 'expert_evidence' && /^expert_evidence:ev-[1-9][0-9]*$/.test(citation.locator))
        )) return citation;
    return { ...citation, library_passage: { knowledge_document_id, chunk_id, chunk_index } };
}

/** Bound and validate citations both at the render edge and when restored. */
export function sanitizePortfolioChatCitations(value: unknown, limit = 24): PortfolioChatCitation[] {
    if (!Array.isArray(value)) return [];
    const out: PortfolioChatCitation[] = [];
    for (const raw of value.slice(0, limit)) {
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) continue;
        const c = raw as Record<string, unknown>;
        if (typeof c.document !== 'string' || !c.document.trim() || c.document.length > 500) continue;
        const locator = typeof c.locator === 'string' && c.locator.length <= 300 ? c.locator.trim() : '';
        const source_type = typeof c.source_type === 'string' && c.source_type.length <= 80 ? c.source_type : null;
        const chunk_id = typeof c.chunk_id === 'number' && Number.isSafeInteger(c.chunk_id) || typeof c.chunk_id === 'string' && c.chunk_id.length <= 160 ? c.chunk_id as string | number : null;
        const page = typeof c.page === 'number' && Number.isSafeInteger(c.page) && c.page >= 0 ? c.page : null;
        const rawUrl = c.url;
        let url: string | null = null;
        if (source_type === 'authorized_view' || locator.startsWith('authorized_view:')) {
            if (isAuthorizedViewSourcePath(rawUrl)) url = rawUrl;
        } else if (isInternalSourcePath(rawUrl)) {
            url = rawUrl;
        } else if (typeof rawUrl === 'string' && rawUrl.length <= 2048) {
            try {
                const parsed = new URL(rawUrl);
                if (['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password) url = parsed.href;
            } catch { /* malformed: render as text */ }
        }
        out.push(withLibraryPassage(
            { document: c.document.trim(), locator, source_type, chunk_id, page, url }, c.library_passage,
        ));
    }
    return out;
}

/** Keep backend sources visible without inventing links for internal records. */
export function toPortfolioChatCitations(sources: ChatSource[] | undefined | null): PortfolioChatCitation[] {
    const seen = new Set<string>();
    const seenDocuments = new Set<string>();
    const unique = (sources ?? []).filter((source) => {
        const key = `${source.type}:${String(source.id)}`;
        if (seen.has(key)) return false;
        seen.add(key);
        // El mismo documento citado por varios fragmentos no se repite en
        // «Fuentes»: una entrada por documento y página.
        if (['document_chunk', 'rag_chunk', 'claim_evidence', 'knowledge_chunk'].includes(String(source.type))) {
            const page = typeof source.page_number === 'number' ? source.page_number : null;
            // Los títulos no identifican documentos: dos informes pueden
            // llamarse igual y citar la misma página. Priorizar el ID del
            // documento (con su namespace), o la URL si el backend no lo da.
            // Sin ambos no podemos afirmar que dos fragmentos sean del mismo documento.
            const identity = source.knowledge_document_id != null
                ? ['knowledge_document', source.knowledge_document_id]
                : source.document_id != null
                    ? ['document', source.document_id]
                    : typeof source.url === 'string' && source.url.trim()
                        ? ['url', source.url.trim()]
                        : ['chunk', source.id];
            const docKey = JSON.stringify([source.type, identity, page]);
            if (seenDocuments.has(docKey)) return false;
            seenDocuments.add(docKey);
        }
        return true;
    });
    return unique.map((source) => {
        const existing = toChatCitations([source])[0];
        let url: string | null = null;
        if (source.type === 'authorized_view') {
            if (isAuthorizedViewSourcePath(source.url)) url = source.url;
        } else if (isInternalSourcePath(source.url)) {
            url = source.url;
        } else if (typeof source.url === 'string') {
            try {
                const parsed = new URL(source.url);
                if ((parsed.protocol === 'https:' || parsed.protocol === 'http:') && !parsed.username && !parsed.password) url = parsed.href;
            } catch { /* Missing or malformed URL: show provenance without a link. */ }
        }
        const expertPassage = source.type === 'expert_evidence'
            && source.table === 'knowledge_chunks'
            && typeof source.library_chunk_id === 'string' && /^[1-9][0-9]*$/.test(source.library_chunk_id)
            && source.row_id === source.library_chunk_id
            && typeof source.library_document_id === 'string' && /^[1-9][0-9]*$/.test(source.library_document_id)
            && typeof source.library_chunk_index === 'string' && /^(?:0|[1-9][0-9]*)$/.test(source.library_chunk_index)
            ? { knowledge_document_id: Number(source.library_document_id), chunk_id: Number(source.library_chunk_id), chunk_index: Number(source.library_chunk_index), retrieval_origin: source.retrieval_origin }
            : null;
        return withLibraryPassage({
            chunk_id: expertPassage?.chunk_id ?? existing?.chunk_id ?? source.id,
            document: existing?.document ?? source.title,
            page: existing?.page ?? null,
            locator: existing?.locator ?? `${source.type}:${String(source.id)}`,
            source_type: existing?.source_type ?? source.type,
            url,
        }, source.type === 'knowledge_chunk' ? source : expertPassage);
    });
}

/** Claves i18n del tipo de fuente: el localizador es un ID técnico, no copy. */
const CITATION_KIND_KEYS: Record<string, TranslationKey> = {
    thesis_version: 'brain.sources.kind.thesisVersion',
    thesis_section: 'brain.sources.kind.thesisSection',
    financial_fact: 'brain.sources.kind.financialFact',
    claim: 'brain.sources.kind.claim',
    claim_evidence: 'brain.sources.kind.claimEvidence',
    document_chunk: 'brain.sources.kind.document',
    rag_chunk: 'brain.sources.kind.document',
    memory_item: 'brain.sources.kind.memoryItem',
    portfolio: 'brain.sources.kind.portfolio',
    position: 'brain.sources.kind.position',
    knowledge_chunk: 'brain.sources.kind.library',
    strategy_lab_verdict: 'brain.sources.kind.strategyLabVerdict',
};

/**
 * Etiqueta legible del tipo de fuente en el idioma activo. El localizador
 * interno (`financial_fact:123`) es un ID técnico y no se muestra al usuario.
 */
export function citationKindLabel(locator: string, t: TranslateFn): string | null {
    const kind = locator.split(':', 1)[0] ?? '';
    const key = CITATION_KIND_KEYS[kind];
    return key ? t(key) : null;
}

/** Etiqueta del tipo solo si aporta algo: "Posición GOOGL" ya dice "Posición". */
export function citationKindLabelFor(citation: { locator: string; document: string }, t: TranslateFn): string | null {
    const label = citationKindLabel(citation.locator, t);
    if (!label) return null;
    return citation.document.trim().toLowerCase().startsWith(label.toLowerCase()) ? null : label;
}
