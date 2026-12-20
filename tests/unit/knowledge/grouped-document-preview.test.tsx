import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { GroupedSearchResults } from '@/components/knowledge/GroupedSearchResults';
import { createTranslator } from '@/lib/i18n/translate';
import type { UniversalSearchResult } from '@/lib/research/universal-search';

const result = (patch: Partial<UniversalSearchResult>): UniversalSearchResult => ({
  entity_type: 'knowledge_chunk', entity_id: 103, document_id: 41,
  title: 'Carta de prueba', text: 'Fragmento sintético', ticker: null, collection: null,
  status: 'ready', source_type: 'fund_letter', source_tier: 'primary', source_trust: null,
  as_of: null, citation: '', scores: { lexical: null, vector: null, rrf: null, reranker: null }, ...patch,
});

describe('Vista previa desde resultados de Biblioteca', () => {
  it('abre el documento de Biblioteca por identidad y conserva la consulta sin inventar ancla de fragmento', () => {
    render(<GroupedSearchResults results={[
      result({}), result({ entity_id: 104 }),
      result({ entity_type: 'document_chunk', title: 'Informe externo' }),
      result({ entity_id: 105, document_id: undefined, title: 'Sin documento identificado' }),
      result({ entity_id: 106, document_id: 42, title: 'Todavía no listo', status: 'draft' }),
    ]} total={5} query="inversión & caja" locale="es" t={createTranslator('es')} />);
    const [library, external, unidentified, notReady] = screen.getAllByRole('article');
    expect(within(library).getByRole('link', { name: 'Carta de prueba' }).getAttribute('href'))
      .toBe('/knowledge?document=41&q=inversi%C3%B3n%20%26%20caja#fragmentos');
    expect(within(library).getByRole('link', { name: 'Buscar en todo' }).getAttribute('href'))
      .toBe('/search?q=inversi%C3%B3n%20%26%20caja');
    expect(within(external).queryByRole('link', { name: 'Informe externo' })).toBeNull();
    expect(within(unidentified).queryByRole('link', { name: 'Sin documento identificado' })).toBeNull();
    expect(within(notReady).queryByRole('link', { name: 'Todavía no listo' })).toBeNull();
  });

  it('enseña autor, fuente original y pendiente de índice sin contradecir el estado', () => {
    render(<GroupedSearchResults results={[
      result({
        author: 'Ada Inversora', semantic_indexed: false,
        source_url: 'https://example.org/carta', source_tier: 'tier_7_user_input',
      }),
      result({
        entity_id: 107, document_id: 43, title: 'Ya indexado',
        semantic_indexed: true, source_url: 'javascript:alert(1)',
      }),
    ]} total={2} query="capital" locale="es" t={createTranslator('es')} />);
    const [pending, indexed] = screen.getAllByRole('article');
    expect(within(pending).getByText('Ada Inversora')).toBeTruthy();
    expect(within(pending).getByText(/Aún no está en el índice/)).toBeTruthy();
    expect(within(pending).getByRole('link', { name: 'Fuente original' })
      .getAttribute('href')).toBe('https://example.org/carta');
    expect(within(indexed).queryByText(/Aún no está en el índice/)).toBeNull();
    expect(within(pending).getByText(/Coincide por el autor: capital|Coincidencia semántica|Relacionado según/)).toBeTruthy();
    // Una URL no http(s) nunca se pinta como enlace de fuente.
    expect(within(indexed).queryByRole('link', { name: 'Fuente original' })).toBeNull();
  });

  it('explica la coincidencia tangencial por autor y avisa si degradó a texto exacto', () => {
    render(<GroupedSearchResults degraded results={[
      result({
        author: 'Autora Ejemplo', title: 'Carta anual',
        text: 'El riesgo se gestiona con margen de seguridad.',
        scores: { lexical: 1, vector: 0, rrf: 0.01, reranker: 0.01 },
      }),
      result({
        entity_id: 108, document_id: 44, title: 'Otro documento',
        text: 'Fragmento sin los términos buscados.',
        scores: { lexical: 0, vector: 0.8, rrf: 0.01, reranker: 0.01 },
      }),
    ]} total={2} query="autora ejemplo" locale="es" t={createTranslator('es')} />);
    expect(screen.getByTestId('knowledge-search-lexical-fallback')).toHaveTextContent(/coincidencias exactas/);
    expect(screen.getByText('Coincide por el autor: autora, ejemplo')).toBeTruthy();
    expect(screen.getByText(/Coincidencia semántica/)).toBeTruthy();
  });

  it('identidad primero y lo solo semántico plegado con conteo, sin descartarlo', () => {
    render(<GroupedSearchResults results={[
      result({ entity_id: 201, document_id: 51, title: 'Tema parecido', author: 'Otra Persona', text: 'riesgo y margen', scores: { lexical: 0, vector: 0.9, rrf: 0.02, reranker: 0.9 } }),
      result({ entity_id: 202, document_id: 52, title: 'Carta anual', author: 'Autora Ejemplo', text: 'riesgo y margen' }),
    ]} total={2} query="autora ejemplo" locale="es" t={createTranslator('es')} />);
    const articles = screen.getAllByRole('article');
    expect(within(articles[0]).getByText('Carta anual')).toBeTruthy();
    const weak = screen.getByTestId('knowledge-search-weak-matches');
    expect(within(weak).getByText(/1 documento\(s\) solo relacionados por tema/)).toBeTruthy();
    expect(within(weak).getByText('Tema parecido')).toBeTruthy();
    expect(weak.tagName).toBe('DETAILS');
    expect((weak as HTMLDetailsElement).open).toBe(false);
  });
});
