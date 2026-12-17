/**
 * Lectura COMPLETA de un endpoint paginado `page`/`page_size` del backend
 * (respuesta `{ items, page_info }`). Criterio de parada: `page_info.has_next`
 * del backend; si `page_info` no llega, la regla de respaldo es la primera
 * página corta (< BACKEND_PAGE_SIZE).
 *
 * Rendimiento: la primera página revela `page_info.total_pages`, así que el
 * resto se pide en OLEADAS PARALELAS de 4 (como lib/paginate-all.ts) en vez
 * de esperar cada página en serie: una cartera de 5 páginas pagaba 5
 * latencias encadenadas en cada pantalla que la lee completa (Cartera,
 * Inicio, ficha, flujos). Sin `total_pages` válido se cae a la serie
 * anterior, que es la única forma de saber dónde acaba.
 *
 * Reglas de veracidad (todas lanzan, nunca entregan una parcial como completa):
 * - Página repetida (su primer elemento ya abrió otra página): el backend o un
 *   proxy no avanza; misma guarda que lib/paginate-all.ts.
 * - Respuesta null/undefined o sin `items` en cualquier página: backend roto,
 *   no «lista vacía».
 * - MAX_PAGES páginas sin agotar (o `total_pages` por encima del tope, que se
 *   rechaza sin pedir el resto): válvula ante un backend en bucle.
 * Un array pelado (contrato antiguo) se acepta como defensa en runtime.
 */

export type BackendPageInfo = {
    page: number;
    page_size: number;
    total_items: number;
    total_pages: number;
    has_next: boolean;
    has_prev: boolean;
};

export type PaginatedBackendResponse<T> = { items: T[]; page_info?: BackendPageInfo };

/** Máximo que acepta el backend: page_size Query(le=200) en las rutas paginadas. */
export const BACKEND_PAGE_SIZE = 200;

/** Válvula de escape: 25 páginas × 200 = 5.000 elementos. No es un límite
 * esperado (carteras de una persona), es el freno ante un backend que no
 * avanza. */
const MAX_PAGES = 25;

/** Páginas pedidas a la vez tras la primera (misma oleada que paginate-all). */
const PARALLEL_WAVE = 4;

type FetchPage<T> = (page: number) => Promise<PaginatedBackendResponse<T> | T[] | null | undefined>;

function capError(): Error {
    return new Error(
        `fetchAllBackendPages: ${MAX_PAGES} páginas (${MAX_PAGES * BACKEND_PAGE_SIZE} elementos) y has_next sigue a true; no se entrega una lista parcial como completa`,
    );
}

/** Valida una página ya pedida y devuelve sus items; lanza como siempre. */
function checkedItems<T>(
    res: PaginatedBackendResponse<T> | T[] | null | undefined,
    page: number,
    seenFirstKeys: Set<string>,
    firstKey: (item: T) => string,
): { items: T[]; pageInfo: BackendPageInfo | undefined } {
    if (Array.isArray(res)) {
        // Contrato antiguo (lista pelada): solo válido como primera y
        // única página; a mitad de serie sería una página repetida.
        throw new Error('fetchAllBackendPages: página sin envoltura paginada a mitad de serie; el backend no cumple el contrato');
    }
    if (res == null || !Array.isArray((res as PaginatedBackendResponse<T>).items)) {
        throw new Error(`fetchAllBackendPages: página ${page} sin items; el backend no cumple el contrato paginado`);
    }
    const { items, page_info: pageInfo } = res;
    const first = items[0];
    if (first !== undefined) {
        const key = firstKey(first);
        if (seenFirstKeys.has(key)) {
            throw new Error(
                `fetchAllBackendPages: página ${page} repite el primer elemento de una página anterior; el backend no avanza, lista incompleta`,
            );
        }
        seenFirstKeys.add(key);
    }
    return { items, pageInfo };
}

export async function fetchAllBackendPages<T>(
    fetchPage: FetchPage<T>,
    firstKey: (item: T) => string,
): Promise<T[]> {
    const firstRes = await fetchPage(1);
    if (Array.isArray(firstRes)) return [...firstRes];
    const seenFirstKeys = new Set<string>();
    const first = checkedItems(firstRes, 1, seenFirstKeys, firstKey);
    const all: T[] = [...first.items];
    const done = first.pageInfo ? !first.pageInfo.has_next : first.items.length < BACKEND_PAGE_SIZE;
    if (done) return all;

    const totalPages = first.pageInfo?.total_pages;
    if (typeof totalPages === 'number' && Number.isSafeInteger(totalPages) && totalPages >= 2) {
        // El total ya dice que no cabe: fallar sin pedir 24 páginas más.
        if (totalPages > MAX_PAGES) throw capError();
        for (let start = 2; start <= totalPages; start += PARALLEL_WAVE) {
            const pages = Array.from(
                { length: Math.min(PARALLEL_WAVE, totalPages - start + 1) },
                (_, i) => start + i,
            );
            const responses = await Promise.all(pages.map((page) => fetchPage(page)));
            responses.forEach((res, i) => {
                const { items, pageInfo } = checkedItems(res, pages[i], seenFirstKeys, firstKey);
                all.push(...items);
                // total_pages mentía: aún queda serie tras la última página.
                if (pages[i] === totalPages && pageInfo?.has_next) throw capError();
            });
        }
        return all;
    }

    // Sin total_pages válido no se sabe dónde acaba: serie con tope, como antes.
    for (let page = 2; ; page += 1) {
        if (page > MAX_PAGES) throw capError();
        const { items, pageInfo } = checkedItems(await fetchPage(page), page, seenFirstKeys, firstKey);
        all.push(...items);
        if (pageInfo ? !pageInfo.has_next : items.length < BACKEND_PAGE_SIZE) return all;
    }
}
