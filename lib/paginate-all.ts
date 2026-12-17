/**
 * Pagina un endpoint `limit`/`offset` hasta agotarlo, con salida adversa
 * explícita: si el backend (o un proxy intermedio) ignora `offset`, cada
 * página repite contenido y un bucle «hasta página corta» no terminaría
 * nunca, colgando la petición y acumulando memoria. En cuanto una página
 * no progresa (su primer elemento ya abrió una página anterior) se lanza
 * error: NUNCA se devuelve una lista parcial que la interfaz pudiera
 * rotular como completa.
 *
 * Rendimiento: las páginas se piden en OLEADAS PARALELAS. Antes cada página
 * esperaba a la anterior (5 páginas de /api/companies ≈ 1 s de render de
 * /research en cadena); ahora la primera página sale sola y las siguientes
 * de 4 en 4 a la vez. El contrato no cambia: se devuelven TODAS las páginas
 * hasta la primera corta, en orden, y la guarda de página repetida sigue
 * lanzando error.
 *
 * Tope opcional (`maxItems`): se impone DURANTE la paginación, no al
 * final. En cuanto una página haría superar el tope se lanza error sin
 * pedir más oleadas, y nunca se pide un offset mayor que el tope (el
 * offset igual al tope sí se sondea: es la única forma de distinguir
 * «exactamente el tope» de «hay más y no cabe»). Sin esto, un documento
 * enorme se descargaba entero en memoria para rechazarlo después.
 *
 * Mensajes: el llamador puede dar el suyo de dominio para la página
 * repetida y para el tope; sin ellos se usan los genéricos de aquí. Así
 * la guarda interna no tapa el mensaje que la pantalla sabe explicar.
 */

/** Páginas pedidas a la vez tras la primera. */
const PARALLEL_WAVE = 4;

export interface PaginateAllOptions {
    /** Máximo de elementos aceptados; superarlo lanza error a mitad de serie. */
    maxItems?: number;
    /** Mensaje de dominio cuando se supera `maxItems`. */
    maxItemsMessage?: string;
    /** Mensaje de dominio cuando una página repite el primer elemento de otra. */
    repeatedPageMessage?: string;
}

export async function paginateAll<T>(
    fetchPage: (offset: number) => Promise<T[]>,
    pageSize: number,
    firstKey: (item: T) => string,
    options?: PaginateAllOptions,
): Promise<T[]> {
    const maxItems = options?.maxItems;
    const repeatedPageError = () => new Error(
        options?.repeatedPageMessage
            ?? 'paginateAll: el backend no avanza con offset (página repetida); índice incompleto',
    );
    const maxItemsError = () => new Error(
        options?.maxItemsMessage
            ?? `paginateAll: the list exceeds the ${maxItems}-item limit; refusing to return a partial list as complete`,
    );
    const checkCap = (current: number, incoming: number) => {
        if (maxItems !== undefined && current + incoming > maxItems) throw maxItemsError();
    };

    const all: T[] = [];
    const seenFirstKeys = new Set<string>();
    const firstPage = await fetchPage(0);
    const firstItem = firstPage[0];
    if (firstItem !== undefined) seenFirstKeys.add(firstKey(firstItem));
    checkCap(0, firstPage.length);
    all.push(...firstPage);
    if (firstPage.length < pageSize) return all;

    for (let offset = pageSize; ; offset += PARALLEL_WAVE * pageSize) {
        // Con tope no se piden offsets más allá de él: si el total ya
        // alcanzó el tope, el sondeo en offset == maxItems decide; pedir
        // más solo descargaría páginas que se van a rechazar.
        const offsets = Array.from(
            { length: PARALLEL_WAVE },
            (_, i) => offset + i * pageSize,
        ).filter((candidate) => maxItems === undefined || candidate <= maxItems);
        if (offsets.length === 0) throw maxItemsError();
        const pages = await Promise.all(offsets.map((candidate) => fetchPage(candidate)));
        for (const page of pages) {
            const first = page[0];
            if (first !== undefined) {
                const key = firstKey(first);
                if (seenFirstKeys.has(key)) throw repeatedPageError();
                seenFirstKeys.add(key);
            }
            checkCap(all.length, page.length);
            all.push(...page);
            if (page.length < pageSize) return all;
        }
    }
}
