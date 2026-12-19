import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DocumentFreshness } from '@/components/knowledge/DocumentFreshness';
import { createTranslator } from '@/lib/i18n/translate';
import type { TranslateFn } from '@/lib/i18n/translate';

// Traducciones mínimas de las claves que pinta el componente.
const t = ((key: string, vars?: Record<string, unknown>) => {
  switch (key) {
    case 'knowledge.freshnessChunks.one':
      return `${vars?.count} fragmento`;
    case 'knowledge.freshnessChunks.other':
      return `${vars?.count} fragmentos`;
    case 'knowledge.freshnessIngested':
      return `Añadido el ${vars?.date}`;
    case 'knowledge.freshnessRagIndexed':
      return `${vars?.indexed} de ${vars?.total} fragmentos en el índice de preguntas`;
    case 'knowledge.freshnessRagUnknown':
      return 'Buscabilidad: sin datos';
    case 'knowledge.freshnessStale':
      return 'Desactualizado';
    case 'knowledge.freshnessStaleTitle':
      return `Contenido del ${vars?.date}: puede estar desactualizado`;
    case 'knowledge.freshnessStaleReason':
      return `Contenido del ${vars?.date}: más de 5 años`;
    default:
      return key;
  }
}) as unknown as TranslateFn;

const base = {
  ingestedAt: '2024-03-05T10:00:00Z',
  chunkCount: 3,
  ragIndexedChunks: 2,
  stale: false,
  staleReferenceDate: '2024-03-05',
  locale: 'es' as const,
  t,
};

describe('DocumentFreshness', () => {
  it('muestra ingesta, fragmentos y fragmentos en el índice de preguntas en lenguaje humano', () => {
    render(<DocumentFreshness {...base} />);
    expect(screen.getByText(/Añadido el 5 mar 2024/)).toBeInTheDocument();
    expect(screen.getByText('3 fragmentos')).toBeInTheDocument();
    expect(screen.getByText('2 de 3 fragmentos en el índice de preguntas')).toBeInTheDocument();
    expect(screen.queryByText('Desactualizado')).not.toBeInTheDocument();
  });

  it('un fragmento usa el singular', () => {
    render(<DocumentFreshness {...base} chunkCount={1} ragIndexedChunks={1} />);
    expect(screen.getByText('1 fragmento')).toBeInTheDocument();
  });

  it('marca desactualizado con el motivo visible, no solo en el título', () => {
    render(<DocumentFreshness {...base} stale staleReferenceDate="2010-01-01" />);
    const badge = screen.getByText('Desactualizado');
    expect(badge).toBeInTheDocument();
    expect(badge.getAttribute('title')).toContain('1 ene 2010');
    expect(screen.getByText('Contenido del 1 ene 2010: más de 5 años')).toBeInTheDocument();
  });

  it('sin contadores calculados no muestra ceros inventados', () => {
    render(<DocumentFreshness {...base} chunkCount={null} ragIndexedChunks={null} />);
    expect(screen.getByText('Buscabilidad: sin datos')).toBeInTheDocument();
    expect(screen.queryByText(/fragmentos?/)).not.toBeInTheDocument();
  });
});

// Auditoría 7, hallazgo 16: las claves usaban {{var}} (doble llave) y el
// interpolador solo sustituye {var}: se pintaba «Ingesta: {9 dic 2026}
// {998} fragmento» y «RAG: {0}/{998} … · {portfolio_research_documents}».
// El test de arriba usa un `t` simulado y no lo cazaba: aquí va el real.
describe('Biblioteca: las claves de frescura sustituyen sus variables', () => {
  it('español: sin llaves literales', () => {
    const t = createTranslator('es');
    expect(t('knowledge.freshnessIngested', { date: '9 dic 2026' })).toBe('Añadido el 9 dic 2026');
    expect(t('knowledge.freshnessChunks.other', { count: '998' })).toBe('998 fragmentos');
    expect(t('knowledge.freshnessChunks.one', { count: '1' })).toBe('1 fragmento');
    expect(t('knowledge.freshnessRagIndexed', { indexed: '0', total: '998' })).toBe(
      '0 de 998 fragmentos en el índice de preguntas',
    );
    expect(t('knowledge.freshnessStaleReason', { date: '9 dic 2026' })).toBe(
      'Contenido del 9 dic 2026: más de 5 años',
    );
  });

  it('inglés: sin llaves literales', () => {
    const t = createTranslator('en');
    expect(t('knowledge.freshnessIngested', { date: 'Dec 9, 2026' })).toBe('Added on Dec 9, 2026');
    expect(t('knowledge.freshnessRagIndexed', { indexed: '0', total: '998' })).toBe(
      '0 of 998 chunks in the question index',
    );
    expect(t('knowledge.freshnessStaleReason', { date: 'Dec 9, 2026' })).toBe(
      'Content from Dec 9, 2026: over 5 years old',
    );
  });
});
