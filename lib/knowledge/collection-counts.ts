/**
 * Mismo criterio para la Biblioteca viva y su copia de solo lectura.
 * Con documentos primero y por uso (más documentos antes; empate por
 * nombre) para que las colecciones útiles no queden enterradas entre
 * las vacías ni en orden de creación; las vacías, plegadas en la UI,
 * en orden alfabético para encontrarlas al añadir o borrar.
 */
type CollectionEntry = {
  count: number;
  name?: string;
  collection?: { name: string };
};

function collectionName(entry: CollectionEntry): string {
  return entry.name ?? entry.collection?.name ?? '';
}

export function splitKnowledgeCollections<T extends CollectionEntry>(entries: readonly T[]) {
  const byName = (a: T, b: T) => collectionName(a).localeCompare(collectionName(b), 'es', { sensitivity: 'base' });
  return {
    nonEmpty: entries.filter((entry) => entry.count > 0).sort((a, b) => b.count - a.count || byName(a, b)),
    empty: entries.filter((entry) => entry.count === 0).sort(byName),
  };
}
