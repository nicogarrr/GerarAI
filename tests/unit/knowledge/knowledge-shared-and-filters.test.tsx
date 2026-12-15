import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { library } = vi.hoisted(() => ({ library: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/knowledge' })); // KnowledgeHubTabs (#7307) lee usePathname: sin mock, null.startsWith
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'user-test' })) })); // sin mock, la página resuelve la sesión real contra MongoDB
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/components/forms/MutationForm', () => ({
  MutationForm: ({ children, className }: { children: React.ReactNode; className?: string }) => (
    <form className={className}>{children}</form>
  ),
}));
vi.mock('@/components/forms/FileUploadInput', () => ({ FileUploadInput: () => null }));
vi.mock('@/components/knowledge/ExtractionRefresh', () => ({ ExtractionRefresh: () => null }));
vi.mock('@/components/knowledge/DeleteDocumentButton', () => ({ DeleteDocumentButton: () => null }));
vi.mock('@/components/knowledge/DeleteCollectionButton', () => ({ DeleteCollectionButton: () => null }));
vi.mock('@/app/(root)/inversores/_components/LibraryChat', () => ({ LibraryChat: () => null }));
vi.mock('@/components/research/MarkdownComponents', () => ({ markdownComponents: {} }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getKnowledgeLibrary: library,
  getKnowledgeDocument: vi.fn(async () => null),
  getKnowledgeDocumentChunks: vi.fn(async () => []),
  createKnowledgeCollectionResult: vi.fn(),
  decideKnowledgePrinciple: vi.fn(),
  extractKnowledgePrinciples: vi.fn(),
  installKnowledgeDefaults: vi.fn(),
  mergeKnowledgePrinciple: vi.fn(),
  reviseKnowledgePrincipleResult: vi.fn(),
  setKnowledgeDocumentTicker: vi.fn(),
  uploadKnowledgeDocumentResult: vi.fn(),
}));

import Knowledge from '@/app/(root)/knowledge/page';

const sharedDoc = (over: Record<string, unknown>) => ({
  id: 1,
  collection_id: 99,
  title: 'Carta compartida',
  author: 'Terry Smith',
  ticker: null,
  document_type: 'fund_letter',
  language: 'en',
  status: 'ready',
  publication_date: null,
  metadata: { parser: 'pypdf' },
  shared: true,
  ...over,
});

describe('Knowledge library · ámbito compartido y filtros locales', () => {
  beforeEach(() => library.mockReset());

  it('muestra collection_name o «Biblioteca compartida» sin celdas ni badges vacíos', async () => {
    library.mockResolvedValue({
      collections: [],
      documents: [
        sharedDoc({ id: 1, title: 'Carta sin colección', collection_id: 999 }),
        sharedDoc({ id: 2, title: 'Libro con nombre', collection_id: 888, collection_name: 'Value Classics', document_type: 'book', language: 'es' }),
      ],
      documentTotal: 2,
      collectionCounts: {},
      principles: [],
      principleTotal: 0,
      proposedTotal: 0,
      jobs: [],
      scope: 'shared',
    });

    render(await Knowledge({ searchParams: Promise.resolve({}) }));
    expect(screen.getByText('Catálogo compartido')).toBeInTheDocument();
    expect(screen.getAllByText('Propias').length).toBe(2);

    const table = screen.getByRole('table');
    expect(within(table).getByText('Biblioteca compartida')).toBeInTheDocument();
    expect(within(table).getByText('Value Classics')).toBeInTheDocument();
  });

  it('filtros tipo/idioma son enlaces de servidor sobre toda la biblioteca (no solo la página)', async () => {
    library.mockResolvedValue({
      collections: [],
      documents: [
        sharedDoc({ id: 1, title: 'Carta 2024', document_type: 'fund_letter', language: 'en' }),
        sharedDoc({ id: 2, title: 'Libro ES', document_type: 'book', language: 'es' }),
        sharedDoc({ id: 3, title: 'Tesis ES', document_type: 'own_thesis', language: 'es' }),
      ],
      documentTotal: 3,
      collectionCounts: {},
      principles: [],
      principleTotal: 0,
      proposedTotal: 0,
      jobs: [],
      scope: 'shared',
    });

    render(await Knowledge({ searchParams: Promise.resolve({}) }));
    const table = screen.getByRole('table');
    expect(within(table).getByText('Carta 2024')).toBeInTheDocument();
    expect(within(table).getByText('Libro ES')).toBeInTheDocument();
    expect(within(table).getByText('Tesis ES')).toBeInTheDocument();

    // Las píldoras navegan con ?docType=&docLang= y sin offset: el
    // backend filtra antes de paginar, así un libro de la página 2
    // aparece al filtrar desde la página 1.
    expect(screen.getByRole('link', { name: 'Libros' })).toHaveAttribute(
      'href', '/knowledge?tab=biblioteca&docType=books#documentos',
    );
    expect(screen.getByRole('link', { name: 'EN' })).toHaveAttribute(
      'href', '/knowledge?tab=biblioteca&docLang=en#documentos',
    );
    expect(library).toHaveBeenCalledWith(expect.objectContaining({ docType: 'all', docLang: 'all' }));
  });

  it('con filtro activo sin resultados en toda la biblioteca ofrece quitar filtros', async () => {
    library.mockResolvedValue({
      collections: [],
      documents: [],
      documentTotal: 3,
      documentFilteredTotal: 0,
      collectionCounts: {},
      principles: [],
      principleTotal: 0,
      proposedTotal: 0,
      jobs: [],
      scope: 'tenant',
    });

    render(await Knowledge({ searchParams: Promise.resolve({ docType: 'books', docLang: 'en' }) }));
    expect(library).toHaveBeenCalledWith(expect.objectContaining({ docType: 'books', docLang: 'en' }));
    expect(screen.getByText('Ningún documento de la biblioteca coincide con los filtros seleccionados.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Quitar filtros' })).toHaveAttribute(
      'href', '/knowledge?tab=biblioteca#documentos',
    );
    // El filtro activo se conserva al cambiar solo el idioma.
    expect(screen.getByRole('link', { name: 'ES' })).toHaveAttribute(
      'href', '/knowledge?tab=biblioteca&docType=books&docLang=es#documentos',
    );
  });

  it('pestaña Principios vacía en ámbito compartido explica la extracción y enlaza a Subir', async () => {
    library.mockResolvedValue({
      collections: [],
      documents: [sharedDoc({ id: 1 })],
      documentTotal: 1,
      collectionCounts: {},
      principles: [],
      principleTotal: 0,
      proposedTotal: 0,
      jobs: [],
      scope: 'shared',
    });

    render(await Knowledge({ searchParams: Promise.resolve({ tab: 'principios' }) }));
    expect(screen.getByText(/Los principios se extraen de tus propios documentos/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Subir PDF o nota' })).toHaveAttribute('href', '/knowledge?tab=subir');
  });
});
