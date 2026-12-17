/**
 * Consulta del buscador de acciones sin diacríticos.
 *
 * El proveedor (Finnhub /search) indexa nombres sin acentos: «Telefónica»
 * no devolvía nada y «Telefonica» sí. Se pliega a NFD y se quitan las marcas
 * combinantes antes de enviar la consulta. Solo cambia la forma de escribir:
 * no añade ni inventa ningún dato.
 */
export function foldSearchQuery(query: string): string {
    return query.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\s+/g, ' ').trim();
}

/**
 * Formas singulares plausibles de una palabra ya plegada (sin tildes):
 * plural en -s («bancos»→«banco», «notas»→«nota»), en -es
 * («acciones»→«accion», «papeles»→«papel», «meses»→«mes») y en -ces de
 * raíz en -z («luces»→«luz», «veces»→«vez»). Se devuelven TODAS las
 * candidatas junto a la forma original, sin elegir una: «frances» es
 * singular (francés) y su plural «franceses» singulariza a «frances» por
 * la vía -es, así que ninguna regla destructiva debe convertirlo en
 * «franz». Casar dos palabras es que sus candidatas se crucen, lo que
 * cubre plural tecleado contra singular indexado y al revés («energia»
 * contra «Energias Renovables») sin diccionario.
 */
export function searchWordVariants(word: string): string[] {
    const variants = [word];
    const lower = word.toLowerCase();
    if (word.length >= 4 && lower.endsWith('s')) variants.push(word.slice(0, -1));
    if (word.length >= 5 && lower.endsWith('es')) variants.push(word.slice(0, -2));
    if (word.length >= 5 && lower.endsWith('ces')) {
        const z = word === word.toUpperCase() ? 'Z' : 'z';
        variants.push(`${word.slice(0, -3)}${z}`);
    }
    return [...new Set(variants)];
}

/** ¿Son la misma palabra en singular/plural (ya plegadas, mismo caso)? */
export function searchWordsMatch(a: string, b: string): boolean {
    if (a === b) return true;
    const variantsB = new Set(searchWordVariants(b));
    return searchWordVariants(a).some((variant) => variantsB.has(variant));
}
