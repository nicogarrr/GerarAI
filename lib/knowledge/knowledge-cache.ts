import type { PrivateViewScope } from '@/lib/auth/private-view-cache';
/**
 * Copia guardada de la biblioteca de /knowledge (colecciones, documentos
 * de la página vista y principios de la página vista) para cuando el motor
 * no responde. La copia volátil va por usuario (una cuenta no ve la biblioteca de otra en este navegador),
 * el dato lleva su fecha (fetchedAt) y una entrada corrupta o con otra
 * forma se descarta entera: sin copia válida no hay vista guardada, solo
 * el error honesto.
 *
 * Solo se guarda el último dato BUENO (la biblioteca fresca del servidor).
 * Un fallo nunca lo pisa: ver components/knowledge/KnowledgeCacheWriter.tsx.
 *
 * La copia es la PÁGINA VISTA (50 documentos y 50 principios como mucho),
 * no la biblioteca entera: documentTotal/principleTotal son los totales
 * reales y documentOffset/principleOffset dicen qué tramo cubre la copia.
 * No incluye fragmentos ni trabajos en curso: son transitorios y el
 * lector de fragmentos necesita el motor de todos modos.
 */
export type CachedKnowledgeDocument = {
    id: number;
    title: string;
    author: string | null;
    publication_date: string | null;
    document_type: string | null;
    status: string;
    display_status?: string | null;
    collection_name: string | null;
    ticker: string | null;
    ingested_at: string | null;
    chunk_count: number | null;
    rag_indexed_chunks: number | null;
    stale: boolean;
    stale_reference_date: string | null;
    shared: boolean;
};

export type CachedKnowledgePrinciple = {
    id: number;
    principle: string;
    category: string;
    status: string;
    /** null si el backend no devolvió un número: se omite, no se inventa. */
    confidence: number | null;
    version: number | null;
    knowledge_document_id: number;
    page_number: number | null;
};

export type CachedKnowledgeLibrary = {
    collections: { id: number; name: string; count: number }[];
    documents: CachedKnowledgeDocument[];
    documentTotal: number;
    documentOffset: number;
    proposedTotal: number;
    principles: CachedKnowledgePrinciple[];
    principleTotal: number;
    principleOffset: number;
    scope: 'tenant' | 'shared';
    fetchedAt: string;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);
const isNonEmptyString = (value: unknown): value is string =>
    typeof value === 'string' && value.trim().length > 0;
const isFiniteNumber = (value: unknown): value is number =>
    typeof value === 'number' && Number.isFinite(value);
const isOptionalString = (value: unknown): value is string | null | undefined =>
    value === undefined || value === null || typeof value === 'string';
const isOptionalFiniteNumber = (value: unknown): value is number | null | undefined =>
    value === undefined || value === null || isFiniteNumber(value);

function isCachedDocument(value: unknown): value is CachedKnowledgeDocument {
    if (!isRecord(value)) return false;
    if (!isFiniteNumber(value.id) || !isNonEmptyString(value.title)) return false;
    if (!isOptionalString(value.author) || !isOptionalString(value.publication_date)) return false;
    if (!isOptionalString(value.document_type) || typeof value.status !== 'string') return false;
    if (!isOptionalString(value.display_status)) return false;
    if (!isOptionalString(value.collection_name) || !isOptionalString(value.ticker)) return false;
    if (!isOptionalString(value.ingested_at)) return false;
    if (!isOptionalFiniteNumber(value.chunk_count) || !isOptionalFiniteNumber(value.rag_indexed_chunks)) return false;
    if (typeof value.stale !== 'boolean') return false;
    if (!isOptionalString(value.stale_reference_date)) return false;
    if (typeof value.shared !== 'boolean') return false;
    return true;
}

function isCachedPrinciple(value: unknown): value is CachedKnowledgePrinciple {
    if (!isRecord(value)) return false;
    if (!isFiniteNumber(value.id) || !isNonEmptyString(value.principle)) return false;
    if (typeof value.category !== 'string' || typeof value.status !== 'string') return false;
    if (!isOptionalFiniteNumber(value.confidence) || !isOptionalFiniteNumber(value.version)) return false;
    if (!isFiniteNumber(value.knowledge_document_id)) return false;
    if (!isOptionalFiniteNumber(value.page_number)) return false;
    return true;
}

function isCachedKnowledgeLibrary(value: unknown): value is CachedKnowledgeLibrary {
    if (!isRecord(value)) return false;
    if (!Array.isArray(value.collections)) return false;
    for (const collection of value.collections) {
        if (!isRecord(collection) || !isFiniteNumber(collection.id)) return false;
        if (!isNonEmptyString(collection.name) || !isFiniteNumber(collection.count)) return false;
    }
    if (!Array.isArray(value.documents) || !value.documents.every(isCachedDocument)) return false;
    if (!isFiniteNumber(value.documentTotal) || !isFiniteNumber(value.documentOffset)) return false;
    if (!isFiniteNumber(value.proposedTotal)) return false;
    if (!Array.isArray(value.principles) || !value.principles.every(isCachedPrinciple)) return false;
    if (!isFiniteNumber(value.principleTotal) || !isFiniteNumber(value.principleOffset)) return false;
    if (value.scope !== 'tenant' && value.scope !== 'shared') return false;
    if (typeof value.fetchedAt !== 'string' || !Number.isFinite(Date.parse(value.fetchedAt))) return false;
    return true;
}

export function readCachedKnowledgeLibrary(scope: PrivateViewScope | null, userId: string): CachedKnowledgeLibrary | null {
    const value = scope?.read('knowledge', userId);
    return isCachedKnowledgeLibrary(value) ? value : null;
}

export function writeCachedKnowledgeLibrary(scope: PrivateViewScope | null, userId: string, entry: CachedKnowledgeLibrary): void {
    if (isCachedKnowledgeLibrary(entry)) scope?.write('knowledge', userId, entry);
}
