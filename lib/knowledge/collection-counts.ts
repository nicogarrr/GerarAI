/** Mismo criterio para la Biblioteca viva y su copia de solo lectura. */
export function splitKnowledgeCollections<T extends { count: number }>(entries: readonly T[]) {
    return {
        nonEmpty: entries.filter((entry) => entry.count > 0),
        empty: entries.filter((entry) => entry.count === 0),
    };
}
