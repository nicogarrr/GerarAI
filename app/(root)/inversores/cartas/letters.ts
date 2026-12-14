/** Agrupa las cartas de la biblioteca por autor. Módulo puro, sin imports: se prueba con node:test. */

export type LetterDoc = {
    id: number;
    title: string;
    author: string | null;
    document_type: string;
    source_url: string | null;
    publication_date: string | null;
    status: string;
};

export type AuthorGroup = {
    key: string;
    name: string;
    letters: LetterDoc[];
};

/** Año que aparece escrito en el título ("... 1977", "1s2023", "ago2018"); null si no hay. No es la fecha de publicación. */
export function titleYear(title: string): number | null {
    const matches = title.match(/(?:19|20)\d{2}/g);
    if (!matches) return null;
    return Number(matches[matches.length - 1]);
}

export function authorKey(name: string): string {
    return name
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '');
}

/** Nombre del grupo de cartas sin autor (clave interna; la página lo traduce al pintarlo). */
export const NO_AUTHOR = 'Sin autor';

/** Solo cartas de fondo listas para leer, agrupadas por autor; sin autor van a "Sin autor". Más recientes primero. */
export function groupLetters(docs: LetterDoc[]): AuthorGroup[] {
    const groups = new Map<string, AuthorGroup>();
    // La misma carta ingerida dos veces (mismo título normalizado y misma
    // fecha o año del título, dentro del mismo autor) salía duplicada en
    // la lista. Se conserva la copia más completa: con PDF y con fecha.
    const seen = new Map<string, LetterDoc>();
    const completeness = (doc: LetterDoc) =>
        (doc.source_url ? 2 : 0) + (doc.publication_date ? 1 : 0);
    for (const doc of docs) {
        if (doc.document_type !== 'fund_letter' || doc.status !== 'ready') continue;
        const name = doc.author?.trim() || NO_AUTHOR;
        const key = authorKey(name) || 'sin-autor';
        const titleKey = authorKey(doc.title);
        const when = doc.publication_date ?? String(titleYear(doc.title) ?? '');
        const dedupeKey = `${key}|${titleKey}|${when}`;
        const previous = seen.get(dedupeKey);
        if (previous) {
            if (completeness(doc) <= completeness(previous)) continue;
            const group = groups.get(key);
            if (group) {
                const index = group.letters.indexOf(previous);
                if (index !== -1) group.letters[index] = doc;
            }
            seen.set(dedupeKey, doc);
            continue;
        }
        seen.set(dedupeKey, doc);
        const group = groups.get(key) ?? { key, name, letters: [] };
        group.letters.push(doc);
        groups.set(key, group);
    }
    // Orden cronológico por la fecha que se ve: la de publicación si existe
    // y, si no, el año del título (la pista que la lista enseña). Antes las
    // cartas sin fecha registrada caían todas al final —una de 2023 quedaba
    // tras una de 1977 con fecha— y el orden parecía aleatorio
    // (auditoría 2026-12-15). Sin fecha ni año, al final.
    const effective = (doc: LetterDoc) =>
        doc.publication_date ?? (titleYear(doc.title) ? `${titleYear(doc.title)}-12-31` : '');
    const byRecent = (a: LetterDoc, b: LetterDoc) => {
        const dateA = effective(a);
        const dateB = effective(b);
        if (dateA !== dateB) return dateA < dateB ? 1 : -1;
        // A igual fecha efectiva, la registrada manda sobre la pista del título.
        if (Boolean(a.publication_date) !== Boolean(b.publication_date)) {
            return a.publication_date ? -1 : 1;
        }
        return a.title.localeCompare(b.title, 'es');
    };
    const out = [...groups.values()];
    for (const group of out) group.letters.sort(byRecent);
    return out.sort((a, b) => b.letters.length - a.letters.length || a.name.localeCompare(b.name, 'es'));
}

export type LetterNeighbors = { older: LetterDoc | null; newer: LetterDoc | null };

/** Carta anterior (más antigua) y siguiente (más reciente) del mismo autor, en el orden de groupLetters. */
export function letterNeighbors(groups: AuthorGroup[], id: number): LetterNeighbors {
    for (const group of groups) {
        const index = group.letters.findIndex((letter) => letter.id === id);
        if (index === -1) continue;
        return { older: group.letters[index + 1] ?? null, newer: group.letters[index - 1] ?? null };
    }
    return { older: null, newer: null };
}
