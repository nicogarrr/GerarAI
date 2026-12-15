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
    /** Nombres de autor tal como están guardados en los documentos del
     *  grupo (variantes fusionadas incluidas): el chat de biblioteca
     *  filtra por el nombre guardado, no por el canónico que se pinta. */
    aliases?: string[];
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

/**
 * Variantes del mismo autor que la biblioteca guarda con nombres
 * distintos y salían como autores duplicados (auditoría 9fb0e4cc:
 * Howard Marks dos veces). Solo identidades explícitas, sin coincidencia
 * por subcadena: «Oaktree» es el fondo de Howard Marks y sus memos son
 * las cartas de ese grupo; cualquier otro autor conserva su nombre.
 */
const CANONICAL_AUTHORS: Record<string, string> = {
    'howard-marks': 'Howard Marks',
    'howard-s-marks': 'Howard Marks',
    'marks-howard': 'Howard Marks',
    'howard-marks-oaktree': 'Howard Marks',
    'howard-marks-oaktree-capital': 'Howard Marks',
    'howard-marks-oaktree-capital-management': 'Howard Marks',
    oaktree: 'Howard Marks',
    'oaktree-capital': 'Howard Marks',
    'oaktree-capital-management': 'Howard Marks',
};

/** Nombre que se pinta para un autor guardado (canónico si es variante conocida). */
export function canonicalAuthorName(name: string): string {
    return CANONICAL_AUTHORS[authorKey(name)] ?? name;
}

const completeness = (doc: LetterDoc) =>
    (doc.source_url ? 4 : 0) + (doc.publication_date ? 2 : 0) + (doc.author?.trim() ? 1 : 0);

/**
 * Clave de duplicado de una carta: título normalizado y año. El año sale
 * primero del título (la pista que ambas copias comparten) y solo si el
 * título no lo trae, de la fecha de publicación: una copia con fecha
 * completa y otra solo con el año en el título son la misma carta, y
 * antes no deduplicaban porque la clave exigía la fecha exacta.
 * Títulos cortos y genéricos («Carta anual 2023») solo deduplican dentro
 * del mismo autor canónico; los largos, también entre variantes de autor.
 */
function dedupeKey(doc: LetterDoc): string {
    const titleKey = authorKey(doc.title);
    const year = titleYear(doc.title) ?? (doc.publication_date ? Number(doc.publication_date.slice(0, 4)) : '');
    const scope = titleKey.split('-').filter(Boolean).length >= 4
        ? ''
        : `${authorKey(canonicalAuthorName(doc.author?.trim() || NO_AUTHOR))}|`;
    return `${scope}${titleKey}|${year}`;
}

/**
 * Quita copias de la misma carta (ver dedupeKey) conservando la más
 * completa: con PDF, con fecha y con autor, en ese orden.
 */
export function dedupeLetters(docs: LetterDoc[]): LetterDoc[] {
    const seen = new Map<string, number>();
    const out: LetterDoc[] = [];
    for (const doc of docs) {
        const key = dedupeKey(doc);
        const index = seen.get(key);
        if (index === undefined) {
            seen.set(key, out.length);
            out.push(doc);
        } else if (completeness(doc) > completeness(out[index])) {
            out[index] = doc;
        }
    }
    return out;
}

/** Solo cartas de fondo listas para leer, agrupadas por autor canónico; sin autor van a "Sin autor". Más recientes primero. */
export function groupLetters(docs: LetterDoc[]): AuthorGroup[] {
    const ready = docs.filter((doc) => doc.document_type === 'fund_letter' && doc.status === 'ready');
    const groups = new Map<string, AuthorGroup>();
    for (const doc of dedupeLetters(ready)) {
        const stored = doc.author?.trim() || NO_AUTHOR;
        const name = canonicalAuthorName(stored);
        const key = authorKey(name) || 'sin-autor';
        const group = groups.get(key) ?? { key, name, aliases: [], letters: [] };
        if (!group.aliases.includes(stored)) group.aliases.push(stored);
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
