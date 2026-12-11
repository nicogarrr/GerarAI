import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createPrivateViewScope, type PrivateViewScope } from '@/lib/auth/private-view-cache';

import { readCachedKnowledgeLibrary, writeCachedKnowledgeLibrary, type CachedKnowledgeLibrary } from '@/lib/knowledge/knowledge-cache';

const entry: CachedKnowledgeLibrary = {
    collections: [{ id: 1, name: 'Cartas', count: 2 }],
    documents: [
        {
            id: 10,
            title: 'Carta anual 2024',
            author: 'Fondo Ejemplo',
            publication_date: '2024-12-31',
            document_type: 'fund_letter',
            status: 'ready',
            collection_name: 'Cartas',
            ticker: null,
            ingested_at: '2025-01-05T10:00:00.000Z',
            chunk_count: 42,
            rag_indexed_chunks: 40,
            stale: false,
            stale_reference_date: null,
            shared: false,
        },
    ],
    documentTotal: 1,
    documentOffset: 0,
    proposedTotal: 0,
    principles: [
        {
            id: 3,
            principle: 'Comprar solo con margen de seguridad.',
            category: 'Valoración',
            status: 'approved',
            confidence: 0.9,
            version: 1,
            knowledge_document_id: 10,
            page_number: 4,
        },
    ],
    principleTotal: 1,
    principleOffset: 0,
    scope: 'tenant',
    fetchedAt: '2026-12-11T10:00:00.000Z',
};

let scope: PrivateViewScope;
beforeEach(() => { localStorage.clear(); scope = createPrivateViewScope('one'); });
afterEach(() => vi.restoreAllMocks());

it('scopes reads and writes by account', () => {
    writeCachedKnowledgeLibrary(scope, 'one', entry);
    expect(readCachedKnowledgeLibrary(scope, 'one')).toEqual(entry);
    expect(readCachedKnowledgeLibrary(scope, 'two')).toBeNull();
});

it.each([
    null,
    'bad',
    '{}',
    'null',
    JSON.stringify({ ...entry, fetchedAt: 'not-a-date' }),
    JSON.stringify({ ...entry, scope: 'everyone' }),
    JSON.stringify({ ...entry, collections: [{ id: 1, name: 'Cartas' }] }),
    JSON.stringify({ ...entry, documents: [{ ...entry.documents[0], title: '' }] }),
    JSON.stringify({ ...entry, documents: [{ ...entry.documents[0], chunk_count: 'many' }] }),
    JSON.stringify({ ...entry, documents: [{ ...entry.documents[0], stale: 'no' }] }),
    JSON.stringify({ ...entry, documentTotal: 'one' }),
    JSON.stringify({ ...entry, principles: [{ ...entry.principles[0], confidence: 'high' }] }),
    JSON.stringify({ ...entry, principles: [{ ...entry.principles[0], knowledge_document_id: 'ten' }] }),
])('rejects malformed cache entry %s', (raw) => {
    let value: unknown = raw;
    if (raw) { try { value = JSON.parse(raw); } catch { /* deliberately malformed */ } }
    scope.write('knowledge', 'one', value);
    expect(readCachedKnowledgeLibrary(scope, 'one')).toBeNull();
});

it('denied storage does not block reading or writing', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('denied');
    });
    expect(readCachedKnowledgeLibrary(scope, 'one')).toBeNull();
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new Error('full');
    });
    const isolated = createPrivateViewScope('one');
    expect(() => writeCachedKnowledgeLibrary(isolated, 'one', entry)).not.toThrow();
    expect(readCachedKnowledgeLibrary(isolated, 'one')).toEqual(entry);
});
