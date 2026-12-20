import { describe, expect, it } from 'vitest';
import { splitKnowledgeCollections } from '@/lib/knowledge/collection-counts';
import { extractionFailureText } from '@/lib/knowledge/job-feedback';

describe('splitKnowledgeCollections', () => {
  it('con documentos por uso y vacías alfabéticas, sin perder ninguna', () => {
    const { nonEmpty, empty } = splitKnowledgeCollections([
      { name: 'Vacía Z', count: 0 },
      { name: 'Poca', count: 2 },
      { name: 'Vacía A', count: 0 },
      { name: 'Mucha', count: 40 },
      { name: 'Media', count: 2 },
    ]);
    expect(nonEmpty.map((entry) => entry.name)).toEqual(['Mucha', 'Media', 'Poca']);
    expect(empty.map((entry) => entry.name)).toEqual(['Vacía A', 'Vacía Z']);
    expect(nonEmpty.length + empty.length).toBe(5);
  });

  it('acepta la forma envuelta de la página viva', () => {
    const { nonEmpty } = splitKnowledgeCollections([
      { collection: { name: 'B' }, count: 1 },
      { collection: { name: 'A' }, count: 9 },
    ]);
    expect(nonEmpty.map((entry) => entry.collection.name)).toEqual(['A', 'B']);
  });
});

describe('extractionFailureText', () => {
  it('motivo accionable cuando no hay texto legible, sin volcar el error', () => {
    const text = extractionFailureText('provider said: no extractable text in scanned pdf');
    expect(text).toMatch(/texto legible/);
    expect(text).not.toMatch(/provider/);
  });

  it('documento desaparecido y fallo genérico se distinguen', () => {
    expect(extractionFailureText('document not found')).toMatch(/ya no está disponible/);
    expect(extractionFailureText('boom')).toMatch(/Vuelve a intentarlo/);
  });
});
