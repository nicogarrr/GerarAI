import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { library, textSearch, documentReader, chunksReader, refresh, locale } = vi.hoisted(() => ({ library: vi.fn(), textSearch: vi.fn(), documentReader: vi.fn(), chunksReader: vi.fn(), refresh: vi.fn(), locale: { value: 'es' } }));
vi.mock('next/navigation', () => ({ usePathname: () => '/knowledge', useRouter: () => ({ refresh }) })); // KnowledgeHubTabs (#7307) lee usePathname: sin mock, null.startsWith
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'user-test' })) })); // sin mock, la página resuelve la sesión real contra MongoDB
vi.mock('next/headers', () => ({ cookies: async () => ({ get: (name: string) => name === 'gerarai_locale' ? { value: locale.value } : undefined }), headers: async () => new Headers() }));
vi.mock('@/components/forms/MutationForm', () => ({ MutationForm: ({ children, className }: { children: React.ReactNode; className?: string }) => <form className={className}>{children}</form> }));
vi.mock('@/components/forms/FileUploadInput', () => ({ FileUploadInput: () => null }));
vi.mock('@/components/knowledge/ExtractionRefresh', () => ({ ExtractionRefresh: () => null }));
vi.mock('@/components/knowledge/DeleteDocumentButton', () => ({ DeleteDocumentButton: () => null }));
vi.mock('@/components/knowledge/DeleteCollectionButton', () => ({ DeleteCollectionButton: () => null }));
vi.mock('@/app/(root)/inversores/_components/LibraryChat', () => ({ LibraryChat: () => null }));
vi.mock('@/components/research/MarkdownComponents', () => ({ markdownComponents: {} }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getKnowledgeLibrary: library, searchResearchLibrary: textSearch, getKnowledgeDocument: documentReader, getKnowledgeDocumentChunks: chunksReader, getKnowledgeDocumentChunkPage: vi.fn(async () => []),
  reviewUploadedThesis: vi.fn(), syncAdoptedThesis: vi.fn(),
  // La página importa las variantes *Result de las mutaciones: nombrarlas
  // en el mock o el render falla con «No "..." export is defined».
  createKnowledgeCollectionResult: vi.fn(), decideKnowledgePrinciple: vi.fn(), extractKnowledgePrinciples: vi.fn(), installKnowledgeDefaults: vi.fn(),
  mergeKnowledgePrinciple: vi.fn(), reviseKnowledgePrincipleResult: vi.fn(), setKnowledgeDocumentTicker: vi.fn(), uploadKnowledgeDocumentResult: vi.fn(),
}));

import Knowledge from '@/app/(root)/knowledge/page';
import { LocaleProvider } from '@/lib/i18n/client';

const doc = (id: number, title: string) => ({ id, title, author: 'Warren Buffett', ticker: null, collection_id: null, document_type: 'investor_letter', status: 'ready', publication_date: null, metadata: {} });
const base = { collections: [], documentTotal: 120, collectionCounts: {}, principles: [], principleTotal: 0, proposedTotal: 0, jobs: [] };

// Biblioteca (30-oct): no había forma de buscar un documento dentro de la
// biblioteca; sólo «Buscar en todo» (/search, texto completo). Ahora un ?q=
// se busca en el backend por título, autor, ticker o texto de los fragmentos
// y la lista lo respeta.
describe('Biblioteca: buscador', () => {
  beforeEach(() => {
    library.mockReset();
    textSearch.mockReset().mockResolvedValue({ results: [], total: 0 });
    documentReader.mockReset().mockResolvedValue(null);
    chunksReader.mockReset().mockResolvedValue([]);
    refresh.mockClear();
    locale.value = 'es';
  });

  it('sin búsqueda muestra el buscador vacío y pide la lista normal', async () => {
    library.mockResolvedValue({ ...base, documents: [doc(1, 'Carta 2019')], documentSearch: null });
    render(await Knowledge({ searchParams: Promise.resolve({}) }));
    const input = screen.getByLabelText('Buscar en la biblioteca') as HTMLInputElement;
    expect(input.name).toBe('q');
    expect(input.value).toBe('');
    expect(input.closest('form')?.getAttribute('action')).toBe('/knowledge');
    expect(input.closest('form')?.getAttribute('method')).toBe('get');
    expect(library).toHaveBeenCalledWith(expect.objectContaining({ q: '' }));
    expect(screen.queryByText('Quitar búsqueda')).toBeNull();
    expect(textSearch).not.toHaveBeenCalled();
    expect(screen.queryByTestId('knowledge-fragment-search-error')).toBeNull();
  });

  it('con ?q= pide la búsqueda al backend, cuenta resultados y conserva la búsqueda al abrir y paginar', async () => {
    library.mockResolvedValue({ ...base, documents: Array.from({ length: 20 }, (_, i) => doc(i + 1, `Carta ${i + 1}`)), documentSearch: { query: 'buffett', total: 73 } });
    render(await Knowledge({ searchParams: Promise.resolve({ q: '  buffett  ' }) }));
    expect(library).toHaveBeenCalledWith(expect.objectContaining({ q: 'buffett' }));
    expect((screen.getByLabelText('Buscar en la biblioteca') as HTMLInputElement).value).toBe('buffett');
    expect(screen.getByText('73 documentos coinciden con «buffett».')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Quitar búsqueda' }).getAttribute('href')).toBe('/knowledge#documentos');
    const reader = screen.getAllByRole('link', { name: 'Carta 1' })[0];
    expect(reader.getAttribute('href')).toBe('/knowledge?document=1&q=buffett#fragmentos');
    const pager = screen.getAllByRole('navigation', { name: 'Páginas de documentos' })[0];
    expect(within(pager).getByText('1-20 de 73')).toBeTruthy();
    expect(within(pager).getByRole('link', { name: 'Siguientes' }).getAttribute('href')).toBe('/knowledge?tab=biblioteca&documentOffset=20&q=buffett');
  });

  it('busca dentro del tipo e idioma seleccionados desde la primera página', async () => {
    library.mockResolvedValue({ ...base, documents: [doc(1, 'Carta de prueba')], documentSearch: null });
    render(await Knowledge({ searchParams: Promise.resolve({ docType: 'letters', docLang: 'es', documentOffset: '20' }) }));
    const search = screen.getByRole('search') as HTMLFormElement;
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'inversión & caja' } });
    const submitted = Object.fromEntries(new FormData(search));
    expect(submitted).toEqual({ q: 'inversión & caja', docType: 'letters', docLang: 'es' });
  });

  it('quitar la consulta no quita los filtros activos', async () => {
    library.mockResolvedValue({ ...base, documents: [], documentSearch: { query: 'caja', total: 0 } });
    render(await Knowledge({ searchParams: Promise.resolve({ q: 'caja', docType: 'letters', docLang: 'es' }) }));
    expect(screen.getByRole('link', { name: 'Quitar búsqueda' })).toHaveAttribute('href', '/knowledge?docType=letters&docLang=es#documentos');
  });

  it.each([
    ['https://example.org/cartas/anual.pdf?edicion=2#page=3', true, true],
    ['https://example.org/cartas/anual.pdf?edicion=2#page=3', false, true],
    [null, true, false],
    ['sin-url-publicada', true, false],
  ] as const)('el lector muestra la fuente original solo si tiene URL válida (%s, compartido=%s)', async (source_url, shared, hasSource) => {
    library.mockResolvedValue({ ...base, documents: [], documentSearch: null });
    documentReader.mockResolvedValue({ ...doc(7, 'Carta de prueba'), source_url, shared, chunk_count: 1 });
    chunksReader.mockResolvedValue([{
      id: 70, knowledge_document_id: 7, chunk_index: 0,
      content: 'El interés compuesto hace el trabajo.', page_number: 1, token_count: 42,
    }]);
    render(await Knowledge({ searchParams: Promise.resolve({ document: '7' }) }));
    const reader = within(screen.getByRole('region', { name: 'Carta de prueba' }));
    expect(reader.getByText('El interés compuesto hace el trabajo.')).toBeInTheDocument();
    const link = reader.queryByRole('link', { name: 'Fuente original' });
    if (hasSource) {
      expect(link).toHaveAttribute('href', source_url);
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noreferrer');
    } else {
      expect(link).not.toBeInTheDocument();
    }
  });

  it('sin coincidencias no invita a subir el primer documento y ofrece la búsqueda universal', async () => {
    library.mockResolvedValue({ ...base, documents: [], documentSearch: { query: 'zzz', total: 0 } });
    render(await Knowledge({ searchParams: Promise.resolve({ q: 'zzz' }) }));
    expect(screen.getByText(/Ningún documento coincide con «zzz»/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Buscar «zzz» en la búsqueda universal' }).getAttribute('href')).toBe('/search?q=zzz');
    expect(screen.queryByText('No hay documentos en esta página.')).toBeNull();
    expect(screen.queryByTestId('knowledge-fragment-search-error')).toBeNull();
  });

  it.each(['principios', 'subir'])('no consulta fragmentos ocultos al abrir %s con una búsqueda en la URL', async (tab) => {
    library.mockResolvedValue({ ...base, documents: [], documentSearch: null });
    await Knowledge({ searchParams: Promise.resolve({ tab, q: 'buffett' }) });
    expect(library).toHaveBeenCalledTimes(1);
    expect(textSearch).not.toHaveBeenCalled();
  });

  it('lanza fragmentos en paralelo con la lista, sin sumar esperas en serie', async () => {
    let resolveLibrary: (value: unknown) => void = () => {};
    library.mockReturnValue(new Promise((resolve) => { resolveLibrary = resolve; }));
    const pending = Knowledge({ searchParams: Promise.resolve({ q: 'buffett' }) });
    await vi.waitFor(() => expect(textSearch).toHaveBeenCalledTimes(1));
    resolveLibrary({ ...base, documents: [doc(1, 'Carta 2019')], documentSearch: { query: 'buffett', total: 1 } });
    render(await pending);
    expect(screen.getAllByRole('link', { name: 'Carta 2019' }).length).toBeGreaterThan(0);
  });

  it('lanza documento y fragmentos en paralelo con la lista, sin esperar a que resuelva', async () => {
    // Re-test 2026-12-20: abrir «Fragmentos» esperaba en serie lista ->
    // documento -> fragmentos; con el motor saturado por la cola de
    // indexado, los fragmentos no cargaban y el aviso de 8 s quedaba
    // sobre el esqueleto. El id ya viene en la URL: el lector sale a la
    // vez que la lista.
    let resolveLibrary: (value: unknown) => void = () => {};
    library.mockReturnValue(new Promise((resolve) => { resolveLibrary = resolve; }));
    documentReader.mockResolvedValue({
      ...doc(7, 'Carta 2019'), shared: false, chunk_count: 1, rag_indexed_chunks: 1,
      ingested_at: '2026-12-01T00:00:00Z', stale: false, stale_reference_date: null,
    });
    chunksReader.mockResolvedValue([{
      id: 70, knowledge_document_id: 7, chunk_index: 0,
      content: 'El interés compuesto hace el trabajo.', page_number: 1, token_count: 42,
    }]);
    const pending = Knowledge({ searchParams: Promise.resolve({ document: '7' }) });
    await vi.waitFor(() => {
      expect(documentReader).toHaveBeenCalledWith(7);
      expect(chunksReader).toHaveBeenCalledWith(7);
    });
    resolveLibrary({ ...base, documents: [doc(7, 'Carta 2019')], documentSearch: null });
    render(await pending);
    expect(screen.getByText(/El interés compuesto hace el trabajo/)).toBeTruthy();
  });

  it.each([
    ['es', 'No se pudieron cargar los fragmentos coincidentes', 'Reintentar'],
    ['en', 'Could not load matching passages', 'Retry'],
  ] as const)('avisa del fallo de fragmentos en %s, conserva documentos y ofrece reintento', async (language: 'es' | 'en', message, button) => {
    locale.value = language;
    library.mockResolvedValue({ ...base, documents: [doc(1, 'Documento local')], documentSearch: { query: 'fixture', total: 1 } });
    textSearch.mockRejectedValue(new Error('private fixture diagnostics'));
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      render(<LocaleProvider locale={language}>{await Knowledge({ searchParams: Promise.resolve({ q: 'fixture', docType: 'books', docLang: 'en' }) })}</LocaleProvider>);
      // Acotado a fragmentos de Biblioteca listos: sin esto el motor
      // universal colaba filings SEC en la pantalla de Biblioteca.
      expect(textSearch).toHaveBeenCalledWith({
        query: 'fixture', docType: 'books', docLang: 'en',
        entityTypes: 'knowledge_chunk', statuses: 'ready',
      });
      expect(screen.getAllByRole('link', { name: 'Documento local' }).length).toBeGreaterThan(0);
      const notice = screen.getByTestId('knowledge-fragment-search-error');
      expect(within(notice).getByRole('alert')).toHaveTextContent(message);
      expect(notice).not.toHaveTextContent('private fixture diagnostics');
      fireEvent.click(within(notice).getByRole('button', { name: button }));
      expect(refresh).toHaveBeenCalledTimes(1);
    } finally { error.mockRestore(); }
  });
});
