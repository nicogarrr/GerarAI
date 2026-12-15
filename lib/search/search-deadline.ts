/**
 * Tope de espera de la búsqueda de la paleta (Ctrl+K).
 *
 * Populares y símbolos propios ya tenían AbortSignal.timeout, pero la
 * búsqueda en sí es una server action: no acepta señal y el AbortController
 * del diálogo no la cancelaba. Con el motor degradado (pool/auth lentos) la
 * paleta se quedaba en «Cargando acciones…» sin límite y sin mensaje. Este
 * deadline convierte la espera infinita en el estado de error honesto que
 * ya pinta el diálogo (con la vía directa por símbolo cuando aplica); la
 * respuesta tardía de la acción se descarta, nunca pinta sobre una
 * consulta posterior. 8 s deja margen al peor camino sano del servidor
 * (master y proveedor en paralelo con sus topes de 2,5/4,5 s, más el
 * rescate SEC acotado) sin colgar la UI.
 */
export const SEARCH_DEADLINE_MS = 8000;

export async function withSearchDeadline<T>(
    run: () => Promise<T>,
    timeoutMs: number = SEARCH_DEADLINE_MS,
    signal?: AbortSignal,
): Promise<T> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let onAbort: (() => void) | undefined;
    const expired = new Promise<never>((_, reject) => {
        timer = setTimeout(() => {
            reject(new DOMException('Search deadline exceeded', 'TimeoutError'));
        }, timeoutMs);
        if (signal) {
            onAbort = () => reject(new DOMException('Search aborted', 'AbortError'));
            if (signal.aborted) onAbort();
            else signal.addEventListener('abort', onAbort, { once: true });
        }
    });
    try {
        return await Promise.race([run(), expired]);
    } finally {
        clearTimeout(timer);
        if (signal && onAbort) signal.removeEventListener('abort', onAbort);
    }
}
