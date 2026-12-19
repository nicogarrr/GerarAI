import React from 'react';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  readings: vi.fn(), doc: vi.fn(), chunks: vi.fn(), page: vi.fn(), request: vi.fn(),
}));
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(), usePathname: () => '/knowledge',
  notFound: () => { throw new Error('not-found'); },
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
  useAiAvailability: () => ({ canStart: false, refresh: async () => false }),
  AiAvailabilityNotice: () => null,
}));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ jsonBody: JSON.stringify, researchRequest: api.request }));
vi.mock('@/components/forms/MutationForm', () => ({
  MutationForm: ({ children }: { children: React.ReactNode }) => <form>{children}</form>,
}));
vi.mock('@/components/forms/FileUploadInput', () => ({ FileUploadInput: () => null }));
vi.mock('@/components/knowledge/ExtractionRefresh', () => ({ ExtractionRefresh: () => null }));
vi.mock('@/components/knowledge/DeleteDocumentButton', () => ({ DeleteDocumentButton: () => null }));
vi.mock('@/components/knowledge/DeleteCollectionButton', () => ({ DeleteCollectionButton: () => null }));
vi.mock('@/components/research/MarkdownComponents', () => ({ markdownComponents: {} }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getKnowledgeLibrary: async () => ({ collections: [], documents: [], documentTotal: 0, collectionCounts: {},
    principles: [], principleTotal: 0, proposedTotal: 0, jobs: [], scope: 'tenant', principlesError: true }),
  getKnowledgeDocumentsForTicker: api.readings,
  getKnowledgeDocument: api.doc,
  getKnowledgeDocumentChunks: api.chunks,
  getKnowledgeDocumentChunkPage: api.page,
  createKnowledgeCollectionResult: vi.fn(), decideKnowledgePrinciple: vi.fn(),
  extractKnowledgePrinciples: vi.fn(), installKnowledgeDefaults: vi.fn(),
  mergeKnowledgePrinciple: vi.fn(), reviseKnowledgePrincipleResult: vi.fn(),
  setKnowledgeDocumentTicker: vi.fn(), uploadKnowledgeDocumentResult: vi.fn(),
}));

import Knowledge from '@/app/(root)/knowledge/page';
import { brainStorageKey, serializeConversation, restoreConversation } from '@/lib/brain/conversation';
import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { ThesisLibrarySource } from '@/components/research/ThesisLibrarySource';
import { askKnowledgeResult } from '@/lib/actions/knowledge-chat.actions';
import { readLibraryContext } from '@/lib/brain/open-brain';

const source = { read: (ticker: string) => api.readings(ticker).catch(() => null), ticker: 'POOL', publishable: true, locale: 'es' as const,
  thesis: { id: 71, status: 'published', version: 4, shared: false } };
const doc = { id: 21, ticker: 'POOL', document_type: 'own_thesis', shared: false, status: 'ready',
  title: 'Tesis POOL v4 (publicada)', author: 'GerarAI', publication_date: '2026-09-03',
  metadata: { auto: 'thesis', ticker: 'POOL', thesis_version_id: 71, thesis_version: 4 },
  ingested_at: '2026-09-04T00:00:00Z', chunk_count: 351, rag_indexed_chunks: 2, stale: false };
const row = { id: 99, knowledge_document_id: 21, chunk_index: 350, page_number: null, token_count: 8,
  content: 'Repurchases may dilute returns.' };
const reader = (query: Record<string, string>) => Knowledge({ searchParams: Promise.resolve(query) });
const exact = { document: '21', thesis: '71', chunk: '99', index: '350' };

describe('Ficha → memoria publicada → Cerebro → pasaje', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    window.sessionStorage.clear();
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
    api.readings.mockResolvedValue([doc, doc]);
    api.doc.mockResolvedValue(doc);
    api.chunks.mockResolvedValue([{ ...row, id: 1, chunk_index: 0, content: 'Primer fragmento.' }]);
    api.page.mockResolvedValue([row]);
  });

  it('conserva una sola referencia aun sin síntesis y regresa al fragmento más allá de la primera página', async () => {
    const sourceView = render(await ThesisLibrarySource(source));
    const link = screen.getByRole('link', { name: /Tesis POOL v4/ });
    expect(link.getAttribute('href')).toBe('/knowledge?document=21&thesis=71#fragmentos');
    expect(screen.getByText(/2 de 351 fragmentos en el índice de preguntas/)).toBeTruthy();
    sourceView.unmount();
    const view = render(<>{await reader({ document: '21', thesis: '71' })}<GlobalBrain userId="u1" /></>);
    expect(document.querySelectorAll('#brain-library-context')).toHaveLength(1);
    expect(readLibraryContext(document.querySelector('#brain-library-context'))).toMatchObject({
      scope: 'library', documentId: 21, ticker: 'POOL', thesisVersionId: 71,
    });
    api.request.mockResolvedValue({ kind: 'doctrina', status: 'fragmentos', retrieval: 'solo_texto',
      message: 'Fragmentos encontrados. Síntesis no disponible.', answers: [{ text: null, citation: {
        document_type: doc.document_type, document_id: doc.id, thesis_version_id: 71, title: doc.title,
        chunk_id: row.id, chunk_index: row.chunk_index, quote: row.content, page_number: null,
        publication_date: doc.publication_date, author: doc.author, source_url: null,
      } }] });
    fireEvent.click(screen.getByRole('button', { name: 'Preguntar a la biblioteca' }));
    const panel = within(await screen.findByRole('dialog'));
    expect(await panel.findByText(/Biblioteca: Tesis POOL v4/)).toBeTruthy();
    const field = panel.getByLabelText('Pregunta al cerebro');
    fireEvent.change(field, { target: { value: 'Repurchases' } });
    fireEvent.keyDown(field, { key: 'Enter', ctrlKey: true });
    const target = await panel.findByRole('link', { name: 'Ver fragmento' });
    expect(api.doc).toHaveBeenCalledTimes(2);
    expect(api.request).toHaveBeenCalledTimes(1);
    expect(api.request.mock.calls[0][0]).toBe('/api/knowledge/chat');
    expect(JSON.parse(api.request.mock.calls[0][1].body)).toMatchObject({
      scope: 'library', document_id: 21, ticker: 'POOL', question: 'Repurchases',
    });
    expect(panel.getAllByText(row.content)).toHaveLength(1);
    expect(panel.getByText(/GerarAI · Tesis POOL v4 .*2026-09-03/)).toBeTruthy();
    expect(target.getAttribute('href')).toBe('/knowledge?document=21&thesis=71&chunk=99&index=350#chunk-99');
    view.unmount();
    render(await reader(exact));
    expect(api.page).toHaveBeenCalledWith(21, 350, 1);
    expect(api.chunks).toHaveBeenCalledTimes(1);
    expect(document.querySelector('#chunk-99')?.textContent).toContain(row.content);
  });

  it('no promociona una versión distinta, ajena, vacía, sin índice documental o en borrador', async () => {
    for (const change of [{ shared: true }, { chunk_count: 0 }, { status: 'pending' }, { metadata: {} },
      { ticker: 'OTHER' }, { metadata: { ...doc.metadata, thesis_version_id: 72 } }]) {
      api.readings.mockResolvedValueOnce([{ ...doc, ...change }]);
      expect(await ThesisLibrarySource(source)).toBeNull();
    }
    api.readings.mockResolvedValueOnce([]);
    expect(await ThesisLibrarySource(source)).toBeNull();
    expect(await ThesisLibrarySource({ ...source, publishable: false })).toBeNull();
    expect(await ThesisLibrarySource({ ...source, thesis: { ...source.thesis, status: 'draft' } })).toBeNull();
    api.readings.mockRejectedValueOnce(new Error('offline'));
    render(await ThesisLibrarySource(source));
    expect(screen.getByRole('status')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('rechaza la versión retirada o ajena tanto al abrir como antes de enviar; no amplía la pregunta', async () => {
    for (const changed of [null, { ...doc, shared: true }, { ...doc, id: 22 },
      { ...doc, metadata: { ...doc.metadata, thesis_version_id: 72 } }]) {
      api.doc.mockResolvedValue(changed);
      await expect(reader(exact)).rejects.toThrow('not-found');
      await expect(askKnowledgeResult('Repurchases', 'library', '', 'respuesta', null, 21, 'POOL', 71))
        .resolves.toMatchObject({ ok: true, answer: { status: 'sin_datos', answers: [] } });
    }
    expect(api.page).not.toHaveBeenCalled();
    expect(api.request).not.toHaveBeenCalled();
  });

  it('un pasaje eliminado, desplazado o de otro documento nunca se sustituye por el de al lado', async () => {
    for (const rows of [[], [{ ...row, id: 100 }], [{ ...row, chunk_index: 1 }],
      [{ ...row, knowledge_document_id: 22 }]]) {
      api.page.mockResolvedValueOnce(rows);
      await expect(reader(exact)).rejects.toThrow('not-found');
    }
    for (const bad of [{ index: '-1' }, { document: '21.0' }, { chunk: 'x' }, { thesis: '0' }, { index: '800' }]) {
      await expect(reader({ ...exact, ...bad })).rejects.toThrow('not-found');
    }
    expect(api.page).toHaveBeenCalledTimes(4);
    expect(api.chunks).not.toHaveBeenCalled();
  });

  it('Cerebro general conserva el pasaje privado al reabrir, sin enviar la cita en el historial', async () => {
    const { chatWithPortfolio } = await vi.importActual<typeof import('@/lib/actions/brain.actions')>('@/lib/actions/brain.actions');
    const sql = {
      type: 'knowledge_chunk', id: 99, chunk_id: 99, chunk_index: 350, knowledge_document_id: 21,
      title: 'Notas de lectura', source_type: 'personal_note', url: '/knowledge?document=21', text: 'Solo en el lector',
    };
    const availability = '/api/settings/llm/availability?feature=chat';
    api.request.mockImplementation(async (path: string) => {
      if (path === availability) return {
        feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed',
        retry_after_seconds: null, resets_at: null,
      } satisfies AiAvailability;
      if (path === '/api/chat') return { answer: 'Respuesta', blocked: false, proposed_actions: [], sources: [sql, sql] };
      throw new Error('Ruta inesperada: ' + path);
    });
    await expect(chatWithPortfolio('¿Qué remarcan las notas?', 'u2')).rejects.toThrow();
    expect(api.request).not.toHaveBeenCalled();
    const result = await chatWithPortfolio('¿Qué remarcan las notas?', 'u1');
    expect(api.request.mock.calls.map(([path]) => path)).toEqual([availability, '/api/chat']);
    expect(result.citations).toHaveLength(1);
    const saved = serializeConversation([{ role: 'assistant', content: result.message, citations: result.citations }]);
    expect(saved).not.toContain('Solo en el lector');
    const history = restoreConversation(saved)!;
    window.sessionStorage.setItem(brainStorageKey('u1'), saved);
    const view = render(<GlobalBrain userId="u1" />);
    fireEvent(window, new CustomEvent('gerarai:open-brain'));
    const link = await screen.findByRole('link', { name: /Notas de lectura · Fragmento 351/ });
    expect(link.getAttribute('href')).toBe('/knowledge?document=21&chunk=99&index=350#chunk-99');
    expect(link).toHaveTextContent('Fragmento 351');
    const query = Object.fromEntries(new URL((link as HTMLAnchorElement).href).searchParams);
    view.unmount();
    api.doc.mockResolvedValue({ ...doc, document_type: 'personal_note', title: sql.title, metadata: {} });
    const read = render(await reader(query));
    expect(api.page).toHaveBeenCalledWith(21, 350, 1);
    expect(document.querySelector('#chunk-99')?.textContent).toContain(row.content);
    read.unmount();
    api.page.mockResolvedValueOnce([]);
    await expect(reader(query)).rejects.toThrow('not-found');
    api.doc.mockResolvedValueOnce(null);
    await expect(reader(query)).rejects.toThrow('not-found');
    expect(api.page).toHaveBeenCalledTimes(2);
    expect(api.chunks).not.toHaveBeenCalled();
    await chatWithPortfolio('¿Y el resto?', 'u1', null, history);
    expect(api.request.mock.calls.map(([path]) => path)).toEqual([availability, '/api/chat', availability, '/api/chat']);
    const posts = api.request.mock.calls.filter(([path]) => path === '/api/chat');
    expect(JSON.parse(posts[1][1].body).history).toEqual([{ role: 'assistant', content: 'Respuesta' }]);
  });
});
