import { describe, expect, it } from 'vitest';
import {
  LIBRARY_PAGE_SIZE,
  explainSearchMatch,
  groupSearchResultsByDocument,
  partitionSearchResultGroups,
  pageNumbers,
} from '@/lib/knowledge/library-search';
import { toUniversalSearchResponse, type UniversalSearchResult } from '@/lib/research/universal-search';

function result(overrides: Partial<UniversalSearchResult> = {}): UniversalSearchResult {
  return {
    entity_type: 'document_chunk',
    entity_id: 1,
    document_id: 10,
    title: 'Carta Q3',
    text: 'fragmento',
    ticker: 'AAPL',
    collection: 'Cartas',
    status: 'active',
    source_type: 'knowledge_document',
    source_tier: 'tier_1',
    source_trust: 0.9,
    as_of: null,
    citation: 'Carta Q3',
    scores: { lexical: null, vector: null, rrf: null, reranker: 0.5 },
    ...overrides,
  };
}

describe('groupSearchResultsByDocument', () => {
  it('uses backend identity, not title or the first source tier', () => {
    const groups = groupSearchResultsByDocument([
      result({ entity_id: 1, text: 'a' }),
      result({ entity_id: 2, document_id: 20, collection: 'Demographics', text: 'b' }),
      result({ entity_id: 3, source_tier: 'tier_3', text: 'c' }),
      result({ entity_id: 1, entity_type: 'knowledge_chunk', text: 'd' }),
    ]);
    expect(groups.map(group => group.results.map(r => r.text))).toEqual([['a', 'c'], ['b'], ['d']]);
    expect(groups.map(group => group.key)).toHaveLength(new Set(groups.map(group => group.key)).size);
    expect(groups[0]?.results.map(r => r.source_tier)).toEqual(['tier_1', 'tier_3']);
  });

  it('keeps chunks without a verified identity separate and does not drop an untitled result', () => {
    const groups = groupSearchResultsByDocument([
      result({ entity_id: 1, title: '  ', citation: 'doc-7', document_id: null }),
      result({ entity_id: 2, title: '  ', citation: 'doc-7', document_id: null }),
    ]);
    expect(groups).toHaveLength(2);
    expect(groups[0]?.title).toBe('doc-7');
  });

  it('uses the backend document metadata for both namespaces', () => {
    const { results } = toUniversalSearchResponse({ items: [
      { entity_type: 'document_chunk', entity_id: 7, metadata: { document_id: 22 } },
      { entity_type: 'knowledge_chunk', entity_id: 7, metadata: { knowledge_document_id: 22 } },
      { entity_type: 'document_chunk', entity_id: 9, metadata: { knowledge_document_id: 22 } },
    ] });
    expect(results.map(item => item.document_id)).toEqual([22, 22, undefined]);
    expect(groupSearchResultsByDocument(results)).toHaveLength(3);
  });
});

describe('pageNumbers', () => {
  it('20 en 20: la página es LIBRARY_PAGE_SIZE', () => {
    expect(LIBRARY_PAGE_SIZE).toBe(20);
  });

  it('ventana de 7 con la actual centrada y extremos recortados', () => {
    expect(pageNumbers(6, 12)).toEqual([3, 4, 5, 6, 7, 8, 9]);
    expect(pageNumbers(1, 12)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(pageNumbers(12, 12)).toEqual([6, 7, 8, 9, 10, 11, 12]);
    expect(pageNumbers(1, 1)).toEqual([1]);
  });
});

describe('explainSearchMatch', () => {
  it('explica por autor aunque el fragmento no nombre los términos', () => {
    expect(explainSearchMatch(
      result({ author: 'Autora Ejemplo', title: 'Carta', text: 'riesgo y margen' }),
      'autora ejemplo',
    )).toEqual({ kind: 'author', terms: ['autora', 'ejemplo'] });
  });

  it('sin término exacto solo dice semántica si el vector puntuó', () => {
    const base = result({ author: null, title: 'Carta', text: 'riesgo y margen', ticker: null, collection: null });
    expect(explainSearchMatch(
      { ...base, scores: { lexical: 0, vector: 0.8, rrf: 0.01, reranker: 0.01 } },
      'autora ejemplo',
    )).toEqual({ kind: 'semantic', terms: [] });
    expect(explainSearchMatch(base, 'autora ejemplo')).toEqual({ kind: 'ranking', terms: [] });
  });
});

describe('partitionSearchResultGroups', () => {
  it('identidad autor/título primero, texto después y semántico plegado aparte', () => {
    const groups = groupSearchResultsByDocument([
      result({ entity_id: 1, document_id: 1, title: 'Tema parecido', author: 'Otra Persona', text: 'riesgo y margen', ticker: null, collection: null, scores: { lexical: 0, vector: 0.9, rrf: 0.02, reranker: 0.9 } }),
      result({ entity_id: 2, document_id: 2, title: 'Notas de mercado', author: 'Alguien', text: 'autora ejemplo citada en el texto', ticker: null, collection: null }),
      result({ entity_id: 3, document_id: 3, title: 'Carta anual', author: 'Autora Ejemplo', text: 'riesgo y margen', ticker: null, collection: null }),
      result({ entity_id: 4, document_id: 4, title: 'Autora Ejemplo: memorias', author: 'Editorial', text: 'riesgo', ticker: null, collection: null }),
    ]);
    const { primary, weak } = partitionSearchResultGroups(groups, 'autora ejemplo');
    // Autor exacto y título exacto (nivel 0, orden del motor entre
    // ellos) antes que la mención en texto, aunque el semántico
    // llegara primero y con mejor score vectorial.
    expect(primary.map((group) => group.title)).toEqual([
      'Carta anual', 'Autora Ejemplo: memorias', 'Notas de mercado',
    ]);
    expect(weak.map((group) => group.title)).toEqual(['Tema parecido']);
  });

  it('dentro del documento el fragmento exacto precede al tangencial en la vista previa', () => {
    const groups = groupSearchResultsByDocument([
      result({ entity_id: 1, document_id: 9, title: 'Carta', author: 'Autora Ejemplo', text: 'fragmento tangencial', ticker: null, collection: null, scores: { lexical: 0, vector: 0.8, rrf: 0.01, reranker: 0.8 } }),
      result({ entity_id: 2, document_id: 9, title: 'Carta', author: 'Autora Ejemplo', text: 'autora ejemplo en el texto', ticker: null, collection: null }),
    ]);
    // Ambos son identidad por autor: no se reordena por texto.
    const { primary, weak } = partitionSearchResultGroups(groups, 'autora ejemplo');
    expect(weak).toEqual([]);
    expect(primary[0]?.results.map((r) => r.entity_id)).toEqual([1, 2]);

    const mixed = groupSearchResultsByDocument([
      result({ entity_id: 3, document_id: 10, title: 'Carta', author: 'Otra', text: 'fragmento tangencial', ticker: null, collection: null, scores: { lexical: 0, vector: 0.8, rrf: 0.01, reranker: 0.8 } }),
      result({ entity_id: 4, document_id: 10, title: 'Carta', author: 'Otra', text: 'margen de seguridad', ticker: null, collection: null }),
    ]);
    const partitioned = partitionSearchResultGroups(mixed, 'margen seguridad');
    expect(partitioned.primary[0]?.results.map((r) => r.entity_id)).toEqual([4, 3]);
  });

  it('si todo es semántico no se pliega la única respuesta', () => {
    const groups = groupSearchResultsByDocument([
      result({ entity_id: 1, document_id: 1, title: 'Tema parecido', author: 'Otra', text: 'riesgo', ticker: null, collection: null, scores: { lexical: 0, vector: 0.9, rrf: 0.02, reranker: 0.9 } }),
    ]);
    const { primary, weak } = partitionSearchResultGroups(groups, 'autora ejemplo');
    expect(primary).toHaveLength(1);
    expect(weak).toEqual([]);
  });
});
