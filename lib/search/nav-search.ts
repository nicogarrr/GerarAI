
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

// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { searchWordsMatch, searchWordVariants } from '../search-query.ts';
export function normalizeNavSearchTerm(text: string): string {
    return text
        .toLocaleLowerCase()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .trim();
}

/**
 * Variantes de lo tecleado para casar singular/plural sin diccionario:
 * «notas» debe encontrar el alias «Nota personal» de Biblioteca, «diarios»
 * el «Diario de decisiones…», «acciones» una «Acción» y «notas personales»
 * la «Nota personal» (cada palabra singulariza por su vía: -s, -es o
 * -ces→-z, ver lib/search-query). La forma exacta siempre va primero
 * («tesis» casa con «Tesis» tal cual) y el producto de variantes se acota:
 * una consulta de navegación es corta.
 */
function termVariants(needle: string): string[] {
    const words = needle.split(' ').filter(Boolean);
    if (!words.length) return [needle];
    let variants = [''];
    for (const word of words) {
        const next: string[] = [];
        for (const prefix of variants) {
            for (const variant of searchWordVariants(word)) {
                next.push(prefix ? `${prefix} ${variant}` : variant);
                if (next.length >= 64) break;
            }
            if (next.length >= 64) break;
        }
        variants = next;
    }
    return [...new Set([needle, ...variants])];
}

export function navItemMatchesSearch(haystacks: readonly string[], term: string): boolean {
    const needle = normalizeNavSearchTerm(term);
    if (!needle) return true;
    const variants = termVariants(needle);
    const needleWords = needle.split(/[^a-z0-9]+/).filter(Boolean);
    return haystacks.some((hay) => {
        const value = normalizeNavSearchTerm(hay);
        if (variants.some((variant) => value.includes(variant))) return true;
        // Singular tecleado contra plural indexado («luz» en «Luces»,
        // «nota» ya casaba por fragmento): palabra a palabra.
        const valueWords = value.split(/[^a-z0-9]+/).filter(Boolean);
        return needleWords.length > 0 && needleWords.every(
            (word) => valueWords.some((candidate) => searchWordsMatch(word, candidate)),
        );
    });
}

export function navSectionMatchesSearch(haystacksPorItem: readonly (readonly string[])[], term: string): boolean {
    return haystacksPorItem.some((haystacks) => navItemMatchesSearch(haystacks, term));
}

/**
 * Coincidencia EXACTA de destino (etiqueta o alias, no el título del grupo
 * ni la descripción): «tesis» casa con el alias Tesis de Biblioteca,
 * «diario» con el alias «Diario de decisiones…» del Laboratorio y «notas»
 * con el alias «Nota personal» (plural incluido, también «notas
 * personales»). También casa una palabra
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
            || (variant.length >= 3 && words.some((word) => searchWordsMatch(word, variant)))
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
): Array<Omit<G, 'items'> & { items: G['items'][number][] }> {
    // El retorno declara lo que de verdad se construye (el grupo sin su
    // items original y con la lista fusionada mutable): afirmar `as G`
    // sobre el spread no era demostrable para un G genérico.
    const out: Array<Omit<G, 'items'> & { items: G['items'][number][] }> = [];
    const byTitle = new Map<string, (typeof out)[number]>();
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
            const copy: (typeof out)[number] = { ...group, items: [...fresh] };
            out.push(copy);
            if (titleKey) byTitle.set(titleKey, copy);
            continue;
        }
        existing.items.push(...fresh);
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
