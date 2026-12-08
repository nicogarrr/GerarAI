import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DocumentFreshness } from '@/components/knowledge/DocumentFreshness';
import type { TranslateFn } from '@/lib/i18n/translate';

// Traducciones mínimas de las claves que pinta el componente.
const t = ((key: string, vars?: Record<string, unknown>) => {
  switch (key) {
    case 'knowledge.freshnessChunks.one':
      return `${vars?.count} fragmento`;
    case 'knowledge.freshnessChunks.other':
      return `${vars?.count} fragmentos`;
    case 'knowledge.freshnessIngested':
      return `Ingesta: ${vars?.date}`;
    case 'knowledge.freshnessRagIndexed':
      return `RAG: ${vars?.indexed}/${vars?.total} con punto registrado · ${vars?.collection}`;
    case 'knowledge.freshnessRagNoCollection':
      return `RAG: ${vars?.indexed}/${vars?.total} con punto registrado`;
    case 'knowledge.freshnessRagUnknown':
      return 'RAG: sin datos';
    case 'knowledge.freshnessStale':
      return 'Desactualizado';
    case 'knowledge.freshnessStaleTitle':
      return `Contenido del ${vars?.date}: puede estar desactualizado`;
    default:
      return key;
  }
}) as unknown as TranslateFn;

const base = {
  ingestedAt: '2024-03-05T10:00:00Z',
  chunkCount: 3,
  ragIndexedChunks: 2,
  ragCollection: 'portfolio_research_documents',
  stale: false,
  staleReferenceDate: '2024-03-05',
  locale: 'es' as const,
  t,
};

describe('DocumentFreshness', () => {
  it('muestra ingesta, fragmentos e índice RAG sin inventar nada', () => {
    render(<DocumentFreshness {...base} />);
    expect(screen.getByText(/Ingesta: 5 mar 2024/)).toBeInTheDocument();
    expect(screen.getByText('3 fragmentos')).toBeInTheDocument();
    expect(screen.getByText('RAG: 2/3 con punto registrado · portfolio_research_documents')).toBeInTheDocument();
    expect(screen.queryByText('Desactualizado')).not.toBeInTheDocument();
  });

  it('un fragmento usa el singular', () => {
    render(<DocumentFreshness {...base} chunkCount={1} ragIndexedChunks={1} />);
    expect(screen.getByText('1 fragmento')).toBeInTheDocument();
  });

  it('marca desactualizado con la fecha de referencia en el título', () => {
    render(<DocumentFreshness {...base} stale staleReferenceDate="2010-01-01" />);
    const badge = screen.getByText('Desactualizado');
    expect(badge).toBeInTheDocument();
    expect(badge.getAttribute('title')).toContain('1 ene 2010');
  });

  it('sin contadores calculados no muestra ceros inventados', () => {
    render(<DocumentFreshness {...base} chunkCount={null} ragIndexedChunks={null} ragCollection={null} />);
    expect(screen.getByText('RAG: sin datos')).toBeInTheDocument();
    expect(screen.queryByText(/fragmentos?/)).not.toBeInTheDocument();
  });

  it('sin colección conocida muestra el recuento RAG sin ella', () => {
    render(<DocumentFreshness {...base} ragCollection={null} />);
    expect(screen.getByText('RAG: 2/3 con punto registrado')).toBeInTheDocument();
  });
});
