import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.hoisted(() => {
    // El job de CI fija FMP_BACKEND_URL=http://127.0.0.1:8000 para el build y los
    // guards. Estos tests verifican el mapa de constantes por defecto
    // (http://localhost:8000), asi que fijan el entorno antes de que se importen
    // los modulos de acciones, que leen BACKEND_URL en ambito de modulo.
    process.env.FMP_BACKEND_URL = 'http://localhost:8000';
});

const { fetchMock, normalizeResearchBody, researchIdentityHeaders, revalidatePath } = vi.hoisted(() => ({
    fetchMock: vi.fn(),
    normalizeResearchBody: vi.fn(async (body: unknown) => ({ body, contentType: null as string | null })),
    researchIdentityHeaders: vi.fn(async () => ({ 'X-Tenant': 'tenant-one' })),
    revalidatePath: vi.fn(),
}));
vi.stubGlobal('fetch', fetchMock);
vi.mock('@/lib/auth/research-identity', () => ({ normalizeResearchBody, researchIdentityHeaders }));
vi.mock('next/cache', () => ({ revalidatePath }));

import {
    getKnowledgeLibrary, ingestLettersCorpusNow, getKnowledgeDocumentsForTicker,
    setKnowledgeDocumentTicker, getKnowledgeDocuments, getKnowledgeLetters,
    deleteKnowledgeDocument, deleteKnowledgeCollection, getKnowledgeDocument,
    getKnowledgeDocumentChunkPage, getKnowledgeDocumentChunks, installKnowledgeDefaults,
    createKnowledgeCollection, uploadKnowledgeDocument, extractKnowledgePrinciples,
    decideKnowledgePrinciple, mergeKnowledgePrinciple, reviseKnowledgePrinciple,
    searchResearchLibrary, getScreenerWorkspace, createCustomMetric, createSavedScreen,
    updateSavedScreen, deleteSavedScreen, getScreenerMetricCoverage, runAdHocScreen,
    runSavedScreen, getFinancialTerminal, getDriverAssumptions, createDriverAssumption,
    getDecisionLessons, proposeDecisionLessons, updateDecisionLesson, decideDecisionLesson,
    getManagementCredibility, createManagementPromise, importManagementCallClaims,
    reconcileManagementCredibility, updateManagementExplanation, getPortfolioIntelligence,
    getKnowledgeGraph, syncKnowledgeGraph, getKnowledgeNeighborhood,
    setKnowledgeDocumentVisibility,
} from '@/lib/actions/research-tools.actions';

const okJson = (payload: unknown = {}) => ({ ok: true, status: 200, headers: new Headers(), json: async () => payload } as Response);
const lastUrl = () => String(fetchMock.mock.calls.at(-1)?.[0]);
const lastInit = () => fetchMock.mock.calls.at(-1)?.[1] as RequestInit;
const lastBody = () => JSON.parse(String(lastInit().body));
const form = (entries: Record<string, string>) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(entries)) f.set(k, v);
    return f;
};

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    fetchMock.mockResolvedValue(okJson());
});

describe('requestJson: errores honestos', () => {
    it('error con JSON -> AppError con el detalle del backend, no "500 Internal"', async () => {
        fetchMock.mockResolvedValue({ ok: false, status: 422, statusText: 'Unprocessable', headers: new Headers(), json: async () => ({ detail: 'ticker desconocido' }) } as Response);
        await expect(getManagementCredibility('AAPL')).rejects.toMatchObject({ code: 'RESEARCH_API_ERROR', statusCode: 422, message: 'ticker desconocido' });
    });

    it('error sin JSON conserva el estado HTTP', async () => {
        fetchMock.mockResolvedValue({ ok: false, status: 503, statusText: 'Service Unavailable', headers: new Headers(), json: async () => { throw new Error('html'); } } as unknown as Response);
        await expect(getManagementCredibility('AAPL')).rejects.toMatchObject({ message: '503 Service Unavailable', statusCode: 503 });
    });

    it('fetch lanzando -> ExternalAPIError envolviendo, no el error crudo', async () => {
        fetchMock.mockRejectedValue(new Error('ECONNREFUSED'));
        await expect(getManagementCredibility('AAPL')).rejects.toMatchObject({ code: 'EXTERNAL_API_ERROR' });
    });

    it('204 -> undefined sin romper', async () => {
        fetchMock.mockResolvedValue({ ok: true, status: 204, headers: new Headers(), json: async () => { throw new Error('empty'); } } as unknown as Response);
        await expect(installKnowledgeDefaults()).resolves.toBeUndefined();
        expect(revalidatePath).toHaveBeenCalledWith('/knowledge');
    });
});

describe('biblioteca de conocimiento', () => {
    it('getKnowledgeLibrary sanea offsets inseguros a 0 y codifica el status', async () => {
        fetchMock
            .mockResolvedValueOnce(okJson([]))
            .mockResolvedValueOnce(okJson({ items: [], total: 0, collection_counts: {} }))
            .mockResolvedValueOnce(okJson({ items: [], total: 0, proposed_total: 0 }))
            .mockResolvedValueOnce(okJson([]));
        await getKnowledgeLibrary({ documentOffset: -3, principleOffset: Number.NaN, status: 'propuesto' });
        expect(fetchMock.mock.calls[1][0]).toContain('offset=0');
        expect(fetchMock.mock.calls[2][0]).toContain('offset=0');
        expect(fetchMock.mock.calls[2][0]).toContain('status=propuesto');
    });

    it('getKnowledgeLibrary: un fallo del panel de trabajos no tumba la Biblioteca', async () => {
        // Re-test 2026-12-20: /jobs rechazaba el Promise.all del abanico
        // y no cargaban ni documentos ni fragmentos, aunque el panel de
        // trabajos es un aviso secundario. Degrada a lista vacía, como
        // ya hacía thesis-sync/failed.
        fetchMock.mockImplementation(async (url: unknown) => {
            const u = String(url);
            if (u.includes('/api/knowledge/jobs')) {
                return { ok: false, status: 503, statusText: 'Service Unavailable', headers: new Headers(), json: async () => ({ detail: 'pool saturado' }) } as Response;
            }
            if (u.includes('/documents/page')) return okJson({ items: [], total: 0, collection_counts: {} });
            if (u.includes('/principles/page')) return okJson({ items: [], total: 0, proposed_total: 0 });
            return okJson([]);
        });
        const library = await getKnowledgeLibrary();
        expect(library.jobs).toEqual([]);
        expect(library.documents).toEqual([]);
    });

    it('getKnowledgeLetters pagina hasta página corta y detecta páginas repetidas', async () => {
        const full = Array.from({ length: 500 }, (_, i) => ({ id: i + 1 }));
        // Oleada paralela: se responde por offset, no por orden de llamada.
        const byOffset = (second: unknown[]) => async (url: unknown) => {
            const offset = Number(new URL(String(url)).searchParams.get('offset'));
            return okJson(offset === 0 ? full : offset === 500 ? second : []);
        };
        fetchMock.mockImplementation(byOffset([{ id: 1 }]));
        // Mensaje de dominio de cartas, no el genérico interno de paginateAll.
        await expect(getKnowledgeLetters()).rejects.toThrow(
            'No se pudo completar el listado de cartas: páginas repetidas.',
        );
        fetchMock.mockReset();
        fetchMock.mockImplementation(byOffset([{ id: 999 }]));
        expect(await getKnowledgeLetters()).toHaveLength(501);
    });

    it('setKnowledgeDocumentTicker normaliza (mayúsculas) y vacío quita el ticker', async () => {
        await setKnowledgeDocumentTicker(5, form({ ticker: '  aapl ' }));
        expect(lastUrl()).toBe('http://localhost:8000/api/knowledge/documents/5');
        expect(lastBody()).toEqual({ ticker: 'AAPL' });
        expect(revalidatePath).toHaveBeenCalledWith('/research/AAPL');
        await setKnowledgeDocumentTicker(5, form({ ticker: '' }));
        expect(lastBody()).toEqual({ ticker: null });
    });

    it('getKnowledgeDocument: 404 -> null; otro error propaga', async () => {
        fetchMock.mockResolvedValue({ ok: false, status: 404, statusText: 'Not Found', headers: new Headers(), json: async () => ({ detail: 'no existe' }) } as Response);
        expect(await getKnowledgeDocument(9)).toBeNull();
        fetchMock.mockResolvedValue({ ok: false, status: 500, statusText: 'ISE', headers: new Headers(), json: async () => ({}) } as Response);
        await expect(getKnowledgeDocument(9)).rejects.toMatchObject({ statusCode: 500 });
    });

    it('ids no positivos se rechazan antes de llamar', async () => {
        await expect(getKnowledgeDocument(0)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await expect(getKnowledgeDocumentChunkPage(-1, 0, 50)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('paginación de fragmentos acotada: limit 1..100, offset >= 0', async () => {
        await getKnowledgeDocumentChunkPage(3, -10, 500);
        expect(lastUrl()).toContain('limit=100&offset=0');
    });

    it('getKnowledgeDocumentChunks sin id devuelve [] sin llamar', async () => {
        expect(await getKnowledgeDocumentChunks(null)).toEqual([]);
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('getKnowledgeDocumentChunks impone el tope de 10.000 DURANTE la paginación', async () => {
        const offsets: number[] = [];
        const fullPage = (offset: number) => Array.from(
            { length: 1000 },
            (_, i) => ({ id: offset + i + 1 }),
        );
        // Documento sin fin: páginas llenas siempre. El error debe llegar
        // sin pedir ningún offset mayor que el tope (antes se descargaba
        // entero y solo se rechazaba al final).
        fetchMock.mockImplementation(async (url: unknown) => {
            const offset = Number(new URL(String(url)).searchParams.get('offset'));
            offsets.push(offset);
            return okJson(fullPage(offset));
        });
        await expect(getKnowledgeDocumentChunks(7)).rejects.toThrow(
            'No se pudo completar la lectura del documento: supera los 10.000 fragmentos.',
        );
        expect(Math.max(...offsets)).toBe(10_000);
        // Exactamente 10.000 (sondeo en 10.000 vacío) sí es lectura completa.
        fetchMock.mockReset();
        fetchMock.mockImplementation(async (url: unknown) => {
            const offset = Number(new URL(String(url)).searchParams.get('offset'));
            return okJson(offset < 10_000 ? fullPage(offset) : []);
        });
        expect(await getKnowledgeDocumentChunks(7)).toHaveLength(10_000);
    });

    it('uploadKnowledgeDocument exige un fichero no vacío y elimina campos en blanco', async () => {
        await expect(uploadKnowledgeDocument(form({ title: 'x' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        const file = new File(['contenido'], 'carta.pdf');
        const f = new FormData();
        f.set('file', file);
        f.set('author', '  ');
        f.set('ticker', 'AAPL');
        await uploadKnowledgeDocument(f);
        expect(f.has('author')).toBe(false);
        expect(f.get('ticker')).toBe('AAPL');
        expect(lastUrl()).toContain('/api/knowledge/documents/upload');
    });

    it('deleteKnowledgeDocument/Collection: ok y fallo con mensaje, nunca lanzan', async () => {
        expect(await deleteKnowledgeDocument(2)).toEqual({ success: true });
        fetchMock.mockRejectedValue(new Error('caído'));
        expect((await deleteKnowledgeDocument(2)).success).toBe(false);
        expect((await deleteKnowledgeCollection(4)).success).toBe(false);
    });

    it('ingestLettersCorpusNow: 202 -> success; fallo -> mensaje', async () => {
        expect(await ingestLettersCorpusNow()).toEqual({ success: true });
        fetchMock.mockRejectedValue(new Error('sin backend'));
        const failed = await ingestLettersCorpusNow();
        expect(failed.success).toBe(false);
        // El texto interno del cliente (ruta del motor, en inglés) ya no llega a la UI.
        expect(failed.success === false && failed.message).not.toContain('ingest-async');
        expect(failed.success === false && failed.message).toMatch(/[áéíóú]/);
    });

    it('getKnowledgeDocumentsForTicker usa la ruta de lecturas listas', async () => {
        await getKnowledgeDocumentsForTicker('AAPL');
        expect(lastUrl()).toBe('http://localhost:8000/api/knowledge/documents?ticker=AAPL&status=ready&limit=50');
    });

    it('getKnowledgeDocuments pide 500', async () => {
        await getKnowledgeDocuments();
        expect(lastUrl()).toContain('limit=500');
    });
});

describe('principios', () => {
    it('createKnowledgeCollection exige nombre y aplica defaults', async () => {
        await expect(createKnowledgeCollection(form({}))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await createKnowledgeCollection(form({ name: 'Value' }));
        expect(lastBody()).toEqual({ name: 'Value', description: '', collection_type: 'custom' });
    });

    it('decide/merge envían actor user y el canonical id', async () => {
        await decideKnowledgePrinciple(3, 'approve');
        expect(lastBody()).toEqual({ action: 'approve', actor: 'user' });
        await mergeKnowledgePrinciple(3, 7);
        expect(lastBody()).toEqual({ action: 'merge', actor: 'user', canonical_principle_id: 7 });
    });

    it('reviseKnowledgePrinciple trocea listas CSV', async () => {
        await reviseKnowledgePrinciple(3, form({ principle: 'p', category: 'c', application_conditions: 'a, b ,,c', exceptions: '' }));
        expect(lastBody()).toMatchObject({ application_conditions: ['a', 'b', 'c'], exceptions: [] });
    });

    it('extractKnowledgePrinciples llama al endpoint y revalida', async () => {
        await extractKnowledgePrinciples(8);
        expect(lastUrl()).toContain('/api/knowledge/documents/8/extract-principles');
    });
});

describe('búsqueda universal', () => {
    it('consulta vacía -> resultado vacío SIN llamar al backend', async () => {
        expect(await searchResearchLibrary({ query: '   ' })).toEqual({ query: '', total: 0, retrieval: {}, results: [] });
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('normaliza ticker a mayúsculas, csv y nulos explícitos', async () => {
        // Respuesta con la forma del contrato (sin lista real el adaptador
        // rechaza el cuerpo, aunque este test solo mira la petición).
        fetchMock.mockResolvedValue(okJson({ query: 'buffett', total: 0, retrieval: {}, results: [], filters: { entity_types: ['document', 'principle'] } }));
        await searchResearchLibrary({ query: 'buffett', ticker: 'aapl', entityTypes: 'document, principle', collectionId: 0 });
        expect(lastBody()).toMatchObject({
            query: 'buffett', ticker: 'AAPL', entity_types: ['document', 'principle'],
            collection_id: null, include_vector: true, page_size: 30,
        });
        // El backend (UniversalSearchRequest) no acepta `limit`: lo ignoraba y
        // devolvía su page_size por defecto (20) en vez de los 30 pedidos.
        expect(lastBody()).not.toHaveProperty('limit');
    });

    it('lee la respuesta paginada del backend (items/page_info) como results/total', async () => {
        // POST /api/search devuelve PaginatedResponse: { items, page_info, query, retrieval }.
        // La página /search lee `results` y `total`: sin adaptarlo, `results.map`
        // reventaba con cualquier búsqueda que encontrara algo.
        const item = { entity_type: 'claim', entity_id: 1, title: 'Revenue grows', text: 'Revenue grows' };
        fetchMock.mockResolvedValue(okJson({
            items: [item],
            page_info: { page: 1, page_size: 50, total_items: 7, total_pages: 1, has_next: false, has_previous: false },
            query: 'revenue', filters: {}, retrieval: { fusion: 'reciprocal_rank_fusion' },
        }));
        const out = await searchResearchLibrary({ query: 'revenue' });
        // Contrato completo (ref 760826059): cada ítem se normaliza a la forma
        // de la página y las métricas ausentes quedan null/'' (la ficha pinta
        // N/D), nunca ceros inventados. Igualdad exacta: prueba los defaults.
        expect(out.results).toEqual([{
            ...item,
            ticker: null, collection: null, status: '', source_type: '', source_tier: '',
            source_url: null, author: null, semantic_indexed: null,
            source_trust: null, as_of: null, citation: '',
            scores: { lexical: null, vector: null, rrf: null, reranker: null },
        }]);
        expect(out.total).toBe(7);
        expect(out.query).toBe('revenue');
        expect(out.retrieval).toEqual({ fusion: 'reciprocal_rank_fusion' });
    });

    it('sigue aceptando la forma antigua (results/total)', async () => {
        const item = { entity_type: 'claim', entity_id: 2, title: 'x', text: 'x' };
        fetchMock.mockResolvedValue(okJson({ query: 'x', total: 1, retrieval: {}, results: [item] }));
        const out = await searchResearchLibrary({ query: 'x' });
        expect(out.results).toEqual([{
            ...item,
            ticker: null, collection: null, status: '', source_type: '', source_tier: '',
            source_url: null, author: null, semantic_indexed: null,
            source_trust: null, as_of: null, citation: '',
            scores: { lexical: null, vector: null, rrf: null, reranker: null },
        }]);
        expect(out.total).toBe(1);
    });

    it('híbrida que agota su presupuesto degrada a FTS sin vector conservando filtros', async () => {
        // Regresión re-test 2026-12-20: un único timeout de 12 s dejaba
        // Biblioteca sin fragmentos aunque el FTS pudiera responder.
        fetchMock
            .mockRejectedValueOnce(new DOMException('timed out', 'TimeoutError'))
            .mockResolvedValueOnce(okJson({
                query: 'autora ejemplo', total: 1, retrieval: { mode: 'lexical_only' },
                filters: {
                    document_types: ['book'], document_language: 'en',
                    entity_types: ['knowledge_chunk'], statuses: ['ready'],
                },
                results: [{
                    entity_type: 'knowledge_chunk', entity_id: 9, title: 'Libro',
                    text: 'fragmento', author: 'Autora Ejemplo', status: 'ready',
                    scores: { lexical: 1, vector: 0, rrf: 0.01, reranker: 0.01 },
                }],
            }));
        const out = await searchResearchLibrary({
            query: 'autora ejemplo', docType: 'books', docLang: 'en',
            entityTypes: 'knowledge_chunk', statuses: 'ready',
        });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        const bodies = fetchMock.mock.calls.map((call) => JSON.parse(String((call[1] as RequestInit).body)));
        expect(bodies[0]).toMatchObject({ include_vector: true, page_size: 30 });
        expect(bodies[1]).toMatchObject({
            include_vector: false, page_size: 20,
            document_types: ['book'], document_language: 'en',
            entity_types: ['knowledge_chunk'], statuses: ['ready'],
        });
        expect(out.results).toHaveLength(1);
        expect(out.retrieval).toMatchObject({ mode: 'lexical_only', degraded_from: 'hybrid_timeout' });
    });

    it.each([502, 503, 504])('híbrida rechazada por saturación (%i) degrada a FTS sin vector', async (status) => {
        // Regresión Biblioteca 2026-12-20: solo timeout/504 degradaban;
        // un 503 de admisión/pool (cola de indexado saturando la CPU)
        // dejaba «sin fragmentos» aunque el FTS pudiera responder.
        fetchMock
            .mockResolvedValueOnce({
                ok: false, status, statusText: 'Busy', headers: new Headers(),
                json: async () => ({ detail: 'busy' }),
            } as Response)
            .mockResolvedValueOnce(okJson({
                query: 'autora ejemplo', total: 1, retrieval: { mode: 'lexical_only' },
                filters: { entity_types: ['knowledge_chunk'], statuses: ['ready'] },
                results: [{
                    entity_type: 'knowledge_chunk', entity_id: 9, title: 'Libro',
                    text: 'fragmento', author: 'Autora Ejemplo', status: 'ready',
                    scores: { lexical: 1, vector: 0, rrf: 0.01, reranker: 0.01 },
                }],
            }));
        const out = await searchResearchLibrary({
            query: 'autora ejemplo', entityTypes: 'knowledge_chunk', statuses: 'ready',
        });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        const bodies = fetchMock.mock.calls.map((call) => JSON.parse(String((call[1] as RequestInit).body)));
        expect(bodies[0]).toMatchObject({ include_vector: true });
        expect(bodies[1]).toMatchObject({ include_vector: false });
        expect(out.results).toHaveLength(1);
        expect(out.retrieval).toMatchObject({ degraded_from: 'hybrid_timeout' });
    });

    it('un 400 de contrato no se enmascara degradando a FTS', async () => {
        fetchMock.mockResolvedValue({
            ok: false, status: 400, statusText: 'Bad Request', headers: new Headers(),
            json: async () => ({ detail: 'filtros inválidos' }),
        } as Response);
        await expect(searchResearchLibrary({ query: 'capital' }))
            .rejects.toMatchObject({ code: 'RESEARCH_API_ERROR', statusCode: 400 });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('un error que no es timeout no se enmascara degradando a FTS', async () => {
        fetchMock.mockRejectedValue(new Error('ECONNREFUSED'));
        await expect(searchResearchLibrary({ query: 'capital' })).rejects.toMatchObject({ code: 'EXTERNAL_API_ERROR' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
});

describe('screeners', () => {
    it('getScreenerWorkspace trae métricas y filtros', async () => {
        fetchMock.mockResolvedValue(okJson([]));
        expect(await getScreenerWorkspace()).toEqual({ metrics: [], screens: [] });
    });

    it('createSavedScreen: criterio a medias -> ValidationError; sin criterios -> ValidationError', async () => {
        await expect(createSavedScreen(form({ name: 'x', left: 'pe' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await expect(createSavedScreen(form({ name: 'x' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('createSavedScreen admite hasta 3 criterios y flags del formulario', async () => {
        await createSavedScreen(form({
            name: 'Barato', left: 'pe', operator: '<', right: '15',
            left_2: 'roe', right_2: '10', left_3: 'deuda', operator_3: '<=', right_3: '1',
            alerts_enabled: 'on',
        }));
        const body = lastBody();
        expect(body.criteria).toHaveLength(3);
        expect(body.criteria[1].operator).toBe('>='); // operador por defecto
        expect(body.alerts_enabled).toBe(true);
    });

    it('updateSavedScreen parsea criteria_json y exige screen_id válido', async () => {
        await updateSavedScreen(form({ screen_id: '4', name: 'n', criteria_json: '[{"left":"pe","operator":"<","right":"10"}]' }));
        expect(lastUrl()).toContain('/api/screeners/screens/4');
        await expect(updateSavedScreen(form({ screen_id: '0', name: 'n', criteria_json: '[]' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
    });

    it('updateSavedScreen acepta los campos visuales (sin JSON) y no trunca a 3 criterios', async () => {
        await updateSavedScreen(form({
            screen_id: '4', name: 'n',
            left: 'pe', operator: '<', right: '10',
            left_2: 'roe', operator_2: '>', right_2: '0.1',
            left_3: 'roic', right_3: '0.15',
            left_4: 'deuda', operator_4: '<=', right_4: '1',
            // Sin tope fijo: el criterio 13 tampoco se trunca en silencio.
            left_13: 'margen', operator_13: '>', right_13: '0.2',
        }));
        const body = lastBody();
        expect(body.criteria).toHaveLength(5);
        expect(body.criteria[4]).toEqual({ left: 'margen', operator: '>', right: '0.2' });
        expect(body.criteria[0]).toEqual({ left: 'pe', operator: '<', right: '10' });
        expect(body.criteria[3]).toEqual({ left: 'deuda', operator: '<=', right: '1' });
        // Criterio a medias en la edición visual: error de validación, no PUT.
        fetchMock.mockClear();
        await expect(updateSavedScreen(form({ screen_id: '4', name: 'n', left: 'pe' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('deleteSavedScreen exige confirmación explícita', async () => {
        await expect(deleteSavedScreen(form({ screen_id: '4' }))).rejects.toThrow('Confirma');
        expect(fetchMock).not.toHaveBeenCalled();
        await deleteSavedScreen(form({ screen_id: '4', confirm: 'on' }));
        expect(lastInit().method).toBe('DELETE');
    });

    it('createCustomMetric exige clave, nombre y fórmula', async () => {
        await expect(createCustomMetric(form({ metric_key: 'x' }))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await createCustomMetric(form({ metric_key: 'fcf_yield', name: 'FCF Yield', formula: 'fcf/mcap' }));
        expect(lastBody()).toMatchObject({ unit: 'decimal', description: '' });
    });

    it('getScreenerMetricCoverage: motor caído -> null (la UI conserva su lista estática)', async () => {
        fetchMock.mockResolvedValue(okJson({ metrics_with_data: ['pe'] }));
        expect(await getScreenerMetricCoverage()).toEqual(['pe']);
        fetchMock.mockRejectedValue(new Error('caído'));
        expect(await getScreenerMetricCoverage()).toBeNull();
    });

    it('runAdHocScreen sin los dos lados -> null sin llamar', async () => {
        expect(await runAdHocScreen({ left: 'pe', operator: '<', right: '' })).toBeNull();
        expect(fetchMock).not.toHaveBeenCalled();
        await runAdHocScreen({ left: 'pe', operator: '<', right: '15' });
        expect(lastBody()).toMatchObject({ ranking_direction: 'desc', criteria: [{ left: 'pe', operator: '<', right: '15' }] });
    });

    it('runSavedScreen valida el id', async () => {
        await expect(runSavedScreen(Number.NaN)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
    });
});

describe('ficha de empresa', () => {
    it('getFinancialTerminal normaliza el ticker y aplica años/periodicidad', async () => {
        await getFinancialTerminal('aapl', { metrics: ' roe ', years: 5, periodicity: 'quarterly' });
        expect(lastUrl()).toBe('http://localhost:8000/api/companies/AAPL/financial-terminal?years=5&periodicity=quarterly&metrics=roe');
    });

    it('createDriverAssumption envía user_override y numéricos', async () => {
        await createDriverAssumption('aapl', form({ driver_key: 'growth', fiscal_year: '2027', value: '0.05', source: 'guía', rationale: 'porque' }));
        expect(lastBody()).toMatchObject({ driver_key: 'growth', fiscal_year: 2027, scenario: 'base', value: 0.05, user_override: true });
        expect(revalidatePath).toHaveBeenCalledWith('/research/AAPL');
        await expect(createDriverAssumption('aapl', form({}))).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
    });

    it('createDriverAssumption acepta números es-ES y rechaza los ambiguos', async () => {
        await createDriverAssumption('aapl', form({ driver_key: 'growth', fiscal_year: '2027', value: '1.234,56', source: 'guía', rationale: 'porque', confidence: '0,7' }));
        expect(lastBody()).toMatchObject({ value: 1234.56, confidence: 0.7 });
        await createDriverAssumption('aapl', form({ driver_key: 'growth', fiscal_year: '2027', value: '12,5', source: 'guía', rationale: 'porque' }));
        expect(lastBody()).toMatchObject({ value: 12.5, confidence: 1 });
        const calls = fetchMock.mock.calls.length;
        await expect(createDriverAssumption('aapl', form({ driver_key: 'g', fiscal_year: '2027', value: '1,234', source: 's', rationale: 'r' })))
            .rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'value', message: expect.stringContaining('ambiguo') });
        await expect(createDriverAssumption('aapl', form({ driver_key: 'g', fiscal_year: '2027', value: '0,05', confidence: '1,5', source: 's', rationale: 'r' })))
            .rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'confidence' });
        expect(fetchMock.mock.calls.length).toBe(calls);
    });

    it('createManagementPromise interpreta el valor objetivo en es-ES', async () => {
        await createManagementPromise('AAPL', form({ promise: 'p', promise_date: '2026-01-01', expected_period: 'FY27', target_value: '1250,5' }));
        expect(lastBody()).toMatchObject({ target_value: 1250.5 });
        await expect(createManagementPromise('AAPL', form({ promise: 'p', promise_date: '2026-01-01', expected_period: 'FY27', target_value: 'abc' })))
            .rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'target_value' });
    });

    it('getDriverAssumptions y credibilidad con ticker codificado', async () => {
        fetchMock.mockResolvedValue(okJson([]));
        await getDriverAssumptions('BRK.B');
        expect(lastUrl()).toContain('/api/companies/BRK.B/driver-assumptions');
    });

    it('lecciones de decisión: lectura compuesta, propuesta, edición y decisión', async () => {
        fetchMock
            .mockResolvedValueOnce(okJson([{ id: 1 }]))
            .mockResolvedValueOnce(okJson({ taxonomy: ['sesgo'] }));
        expect(await getDecisionLessons('AAPL')).toEqual({ lessons: [{ id: 1 }], taxonomy: ['sesgo'] });
        await proposeDecisionLessons('AAPL');
        expect(lastUrl()).toContain('/decision-lessons/propose');
        await updateDecisionLesson('AAPL', 2, form({ taxonomy: 't', cause: 'c', error: 'e', lesson: 'l', future_application: 'f' }));
        expect(lastInit().method).toBe('PUT');
        await decideDecisionLesson('AAPL', 2, 'reject');
        expect(lastBody()).toEqual({ action: 'reject' });
    });

    it('promesas de management: opcionales a null, explicación y reconciliación', async () => {
        await createManagementPromise('AAPL', form({ promise: 'p', promise_date: '2026-01-01', expected_period: 'FY27' }));
        expect(lastBody()).toMatchObject({ metric: null, target_value: null, source_document_id: null });
        await importManagementCallClaims('AAPL');
        expect(lastUrl()).toContain('import-call-claims');
        await reconcileManagementCredibility('AAPL');
        expect(lastUrl()).toContain('reconcile');
        await updateManagementExplanation('AAPL', 5, form({ explanation: 'por el dividendo' }));
        expect(lastUrl()).toContain('/promises/5/explanation');
    });
});

describe('inteligencia y grafo', () => {
    it('getPortfolioIntelligence acota años a 1..20', async () => {
        await getPortfolioIntelligence(999);
        expect(lastUrl()).toContain('years=20');
        await getPortfolioIntelligence(0);
        expect(lastUrl()).toContain('years=1');
    });

    it('getKnowledgeGraph acota limit 1..500 y normaliza ticker', async () => {
        await getKnowledgeGraph({ limit: 9999, ticker: 'aapl', nodeTypes: 'company' });
        expect(lastUrl()).toBe('http://localhost:8000/api/knowledge-graph?limit=500&node_types=company&ticker=AAPL');
    });

    it('getKnowledgeNeighborhood acota depth 1..4 y valida nodeId', async () => {
        await getKnowledgeNeighborhood(7, 99);
        expect(lastUrl()).toContain('/nodes/7/neighbors?depth=4');
        await expect(getKnowledgeNeighborhood(0)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
    });

    it('syncKnowledgeGraph revalida el grafo', async () => {
        await syncKnowledgeGraph();
        expect(revalidatePath).toHaveBeenCalledWith('/knowledge-graph');
    });
});

describe('ids en la ruta del backend (server action con argumentos del cliente)', () => {
    it('updateManagementExplanation rechaza un promiseId que no es entero positivo y no llama al backend', async () => {
        const f = form({ explanation: 'x' });
        await expect(updateManagementExplanation('AAPL', '../../../portfolio/holdings/1' as unknown as number, f)).rejects.toThrow();
        await expect(updateManagementExplanation('AAPL', -1, f)).rejects.toThrow();
        expect(fetchMock).not.toHaveBeenCalled();
    });
});

describe('CT-02: precio de Biblioteca en formato es-ES', () => {
    it('«1.000» son mil euros (100000 centimos), no uno', async () => {
        await setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '1.000', share_confirm: '1',
        }));
        expect(lastBody()).toEqual({ visibility: 'community', price_cents: 100_000 });
    });

    it('«9,5» y «1.000,50» se parsean como en Comunidad', async () => {
        await setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '9,5', share_confirm: '1',
        }));
        expect(lastBody().price_cents).toBe(950);
        // 1.000,50 supera el maximo de 1.000 €: error claro, no NaN ni gratis.
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '1.000,50', share_confirm: '1',
        }))).rejects.toMatchObject({ field: 'price_eur' });
    });

    it('el error conserva el motivo EXACTO del parser, no un rango genérico', async () => {
        // Tres decimales: el motivo es de formato, no de rango.
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '1,000', share_confirm: '1',
        }))).rejects.toMatchObject({ field: 'price_eur', message: expect.stringMatching(/decimales/) });
        // Por encima del tope: el motivo es el máximo.
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '2.000', share_confirm: '1',
        }))).rejects.toMatchObject({ field: 'price_eur', message: expect.stringMatching(/supera el máximo/) });
        // Texto que no es número: motivo de formato.
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: 'caro', share_confirm: '1',
        }))).rejects.toMatchObject({ field: 'price_eur', message: expect.stringMatching(/debe ser un número/) });
    });

    it('matriz de cambio de visibilidad: precio solo viaja con community y confirmación', async () => {
        // community sin precio: gratis declarado (null explícito).
        await setKnowledgeDocumentVisibility(7, form({ visibility: 'community', share_confirm: '1' }));
        expect(lastBody()).toEqual({ visibility: 'community', price_cents: null });
        // privada sin precio: null.
        await setKnowledgeDocumentVisibility(7, form({ visibility: 'tenant_private' }));
        expect(lastBody()).toEqual({ visibility: 'tenant_private', price_cents: null });
        // privada CON precio escrito: no viaja (no se vuelve de pago en
        // silencio ni gratis: el precio se descarta con la visibilidad).
        await setKnowledgeDocumentVisibility(7, form({ visibility: 'tenant_private', price_eur: '9,5' }));
        expect(lastBody()).toEqual({ visibility: 'tenant_private', price_cents: null });
        // community sin confirmar: error antes del backend.
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '9,5',
        }))).rejects.toMatchObject({ field: 'share_confirm' });
        // Precio inválido: error antes del backend, nunca «gratis» en silencio.
        const calls = fetchMock.mock.calls.length;
        await expect(setKnowledgeDocumentVisibility(7, form({
            visibility: 'community', price_eur: '0', share_confirm: '1',
        }))).rejects.toMatchObject({ field: 'price_eur' });
        expect(fetchMock.mock.calls.length).toBe(calls);
    });

    const uploadForm = (price: string) => {
        const f = new FormData();
        f.set('file', new File(['tesis'], 'tesis.md', { type: 'text/markdown' }));
        f.set('visibility', 'community');
        f.set('share_confirm', '1');
        if (price) f.set('price_eur', price);
        return f;
    };

    it('subida de pago: «1.000» llega como 100000 al body del PATCH; el inválido no llama', async () => {
        fetchMock.mockResolvedValue(okJson({ knowledge_document_id: 7 }));
        await uploadKnowledgeDocument(uploadForm('1.000'));
        const patch = fetchMock.mock.calls.find((c) => String(c[0]).includes('/visibility'));
        expect(patch).toBeDefined();
        expect(JSON.parse(String((patch?.[1] as RequestInit).body)))
            .toEqual({ visibility: 'community', price_cents: 100000 });
        // Precio inválido: rechazo antes de NINGUNA llamada al backend.
        const calls = fetchMock.mock.calls.length;
        await expect(uploadKnowledgeDocument(uploadForm('1,000')))
            .rejects.toMatchObject({ field: 'price_eur', message: expect.stringMatching(/decimales/) });
        expect(fetchMock.mock.calls.length).toBe(calls);
    });

    it('subida duplicada (409 knowledge_upload_duplicate): ValidationError clara, no doble subida', async () => {
        fetchMock.mockResolvedValue({
            ok: false, status: 409, headers: new Headers(),
            json: async () => ({ detail: { code: 'knowledge_upload_duplicate', message: 'dup' } }),
        } as Response);
        await expect(uploadKnowledgeDocument(uploadForm('9,5')))
            .rejects.toMatchObject({ field: 'duplicate_upload', message: 'El documento ya existe' });
        // Otro error del backend propaga tal cual (no se reintenta ni se disfraza).
        fetchMock.mockResolvedValue({
            ok: false, status: 500, headers: new Headers(),
            json: async () => ({ detail: 'boom' }),
        } as Response);
        await expect(uploadKnowledgeDocument(uploadForm('9,5')))
            .rejects.toMatchObject({ code: 'RESEARCH_API_ERROR', statusCode: 500 });
    });
});
