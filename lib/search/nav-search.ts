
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

/**
 * Variantes de lo tecleado para casar singular/plural sin diccionario:
 * «notas» debe encontrar el alias «Nota personal» de Biblioteca y «diarios»
 * el «Diario de decisiones…», igual que «nota»/«diario» ya lo hacían. Solo
 * se recorta la -s final de palabras de 4+ letras («mes» no casa con «me»)
 * y la forma exacta siempre va primero («tesis» casa con «Tesis» tal cual).
 */
function termVariants(needle: string): string[] {
    if (needle.length >= 4 && needle.endsWith('s') && !needle.includes(' ')) {
        return [needle, needle.slice(0, -1)];
    }
    return [needle];
}

export function navItemMatchesSearch(haystacks: readonly string[], term: string): boolean {
    const needle = normalizeNavSearchTerm(term);
    if (!needle) return true;
    const variants = termVariants(needle);
    return haystacks.some((hay) => {
        const value = normalizeNavSearchTerm(hay);
        return variants.some((variant) => value.includes(variant));
    });
}

export function navSectionMatchesSearch(haystacksPorItem: readonly (readonly string[])[], term: string): boolean {
    return haystacksPorItem.some((haystacks) => navItemMatchesSearch(haystacks, term));
}

/**
 * Coincidencia EXACTA de destino (etiqueta o alias, no el título del grupo
 * ni la descripción): «tesis» casa con el alias Tesis de Biblioteca,
 * «diario» con el alias «Diario de decisiones…» del Laboratorio y «notas»
 * con el alias «Nota personal» (plural incluido). También casa una palabra
 * entera de la etiqueta/alias («notes» con «Personal note»). Es la señal
 * para poner la sección por delante de las empresas homónimas (empresas
 * turcas para «tesis») y para no ofrecer el pseudo-símbolo directo.
 */
export function navExactMatch(haystacks: readonly string[], term: string): boolean {
    const needle = normalizeNavSearchTerm(term);
    if (!needle) return false;
    const variants = termVariants(needle);
    return haystacks.some((hay) => {
        const value = normalizeNavSearchTerm(hay);
        if (!value) return false;
        const words = value.split(/[^a-z0-9]+/).filter(Boolean);
        return variants.some((variant) => (
            value === variant
            || value.startsWith(`${variant} `)
            || (variant.length >= 3 && words.includes(variant))
        ));
    });
}

/**
 * Fusiona grupos con el mismo encabezado («Principal» salía dos veces: el
 * catálogo tiene dos secciones con ese título, y el título se compara sin
 * mayúsculas ni tildes) y deduplica destinos por href EN TODA la paleta:
 * el mismo destino no sale dos veces ni dentro de un grupo ni en dos
 * secciones distintas, conservando la primera aparición. Sin encabezado
 * no se fusiona: cada sección anónima conserva su identidad (pero sus
 * destinos tampoco se repiten). Los grupos que quedan vacíos desaparecen.
 */
export function mergeNavGroups<G extends { sectionTitle: string; items: readonly { item: { href: string } }[] }>(
    groups: readonly G[],
): G[] {
    const out: G[] = [];
    const byTitle = new Map<string, G>();
    const seenHrefs = new Set<string>();
    for (const group of groups) {
        const fresh = group.items.filter(({ item }) => {
            if (seenHrefs.has(item.href)) return false;
            seenHrefs.add(item.href);
            return true;
        });
        if (fresh.length === 0) continue;
        const titleKey = group.sectionTitle ? normalizeNavSearchTerm(group.sectionTitle) : '';
        const existing = titleKey ? byTitle.get(titleKey) : undefined;
        if (!existing) {
            const copy = { ...group, items: [...fresh] } as G;
            out.push(copy);
            if (titleKey) byTitle.set(titleKey, copy);
            continue;
        }
        (existing as { items: { item: { href: string } }[] }).items.push(...fresh);
    }
    return out;
}

/**
 * La sección exacta, PRIMERA de verdad: no basta con poner las rutas antes
 * que las empresas si dentro de las rutas manda otro destino que solo casa
 * por descripción («alertas» dejaba Watchlist, cuya descripción menciona
 * alertas, delante de Alertas). El grupo que contiene el destino exacto
 * sube al frente y ese destino abre su grupo; el resto conserva su orden.
 */
export function orderNavGroupsExactFirst<G extends { items: readonly { item: { href: string } }[] }>(
    groups: readonly G[],
    exactHref: string | undefined,
): G[] {
    if (!exactHref) return [...groups];
    const groupIndex = groups.findIndex((group) => group.items.some(({ item }) => item.href === exactHref));
    if (groupIndex < 0) return [...groups];
    const group = groups[groupIndex];
    const itemIndex = group.items.findIndex(({ item }) => item.href === exactHref);
    const orderedGroup = itemIndex > 0
        ? { ...group, items: [group.items[itemIndex], ...group.items.filter((_, i) => i !== itemIndex)] } as G
        : group;
    return [orderedGroup, ...groups.filter((_, i) => i !== groupIndex)];
}
