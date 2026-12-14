
/**
 * Coincidencia del buscador global (Ctrl+K) con las secciones de la app.
 *
 * Antes solo se miraba la etiqueta del destino: escribir "cartera" no
 * encontraba nada porque los items del grupo Cartera se llaman Resumen,
 * Inteligencia, Exposiciones... La promesa del diálogo ("salta a una sección
 * de GerarAI") quedaba incumplida para el propio nombre de la sección. Ahora
 * casa con el título de la sección, la etiqueta del destino y su descripción,
 * sin distinguir tildes ("inversión" encuentra "inversion").
 *
 * Los textos llegan YA RESUELTOS al locale activo (el llamador los traduce
 * con t()): las claves nav.* viven en lib/constants.ts.
 */
export function normalizeNavSearchTerm(text: string): string {
    return text
        .toLocaleLowerCase()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .trim();
}

export function navItemMatchesSearch(haystacks: readonly string[], term: string): boolean {
    const needle = normalizeNavSearchTerm(term);
    if (!needle) return true;
    return haystacks.some((hay) => normalizeNavSearchTerm(hay).includes(needle));
}

export function navSectionMatchesSearch(haystacksPorItem: readonly (readonly string[])[], term: string): boolean {
    return haystacksPorItem.some((haystacks) => navItemMatchesSearch(haystacks, term));
}

/**
 * Coincidencia EXACTA de destino (etiqueta o alias, no el título del grupo):
 * «tesis» casa con el alias Tesis de Biblioteca y «diario» con el alias
 * «Diario de decisiones…» del Laboratorio. Es la señal para poner la sección
 * por delante de las empresas homónimas (empresas turcas para «tesis»).
 */
export function navExactMatch(haystacks: readonly string[], term: string): boolean {
    const needle = normalizeNavSearchTerm(term);
    if (!needle) return false;
    return haystacks.some((hay) => {
        const value = normalizeNavSearchTerm(hay);
        return value === needle || value.startsWith(`${needle} `);
    });
}

/**
 * Fusiona grupos con el mismo encabezado («Principal» salía dos veces: el
 * catálogo tiene dos secciones con ese título) y deduplica destinos por
 * href conservando el primer orden. Sin encabezado no se fusiona: cada
 * sección anónima conserva su identidad.
 */
export function mergeNavGroups<G extends { sectionTitle: string; items: readonly { item: { href: string } }[] }>(
    groups: readonly G[],
): G[] {
    const out: G[] = [];
    const byTitle = new Map<string, G>();
    for (const group of groups) {
        const existing = group.sectionTitle ? byTitle.get(group.sectionTitle) : undefined;
        if (!existing) {
            const copy = { ...group, items: [...group.items] } as G;
            out.push(copy);
            if (group.sectionTitle) byTitle.set(group.sectionTitle, copy);
            continue;
        }
        const seen = new Set(existing.items.map(({ item }) => item.href));
        (existing as { items: { item: { href: string } }[] }).items.push(
            ...group.items.filter(({ item }) => !seen.has(item.href)),
        );
    }
    return out;
}
