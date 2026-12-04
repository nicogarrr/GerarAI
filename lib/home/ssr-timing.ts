/**
 * Atribucion del TTFB del documento SSR (layout de app/(root)).
 *
 * Server-Timing de /api/home/* mide solo las rutas de API; el documento HTML
 * de /inicio, /portfolio y la ficha llega con TTFB de 1 a 21 s sin que ningun
 * log diga en que tramo se va. Un layout no puede poner cabeceras de la
 * respuesta, asi que cada tramo se escribe en el log del servidor Next
 * (`[ssr-timing] ...`), que el piloto ya lee junto a `[research-api]`.
 *
 * Solo observabilidad: no cambia ni el render ni el orden de las lecturas, y
 * solo registra duraciones en ms (sin datos del usuario). Se registra siempre
 * que el layout tarde al menos `SSR_TIMING_LOG_MIN_MS`, para no inundar el log.
 *
 * Tramos:
 *  - queue: de que el middleware termino a que arranca el layout (cola del
 *    proceso Next / event loop ocupado). Solo existe si el middleware sello
 *    `x-mw-start`.
 *  - auth, i18n, cookies: lecturas del layout, cada una con su duracion.
 *  - total: de que arranco el layout a que devuelve el arbol (los hijos
 *    hacen streaming despues y no cuentan aqui).
 *  - rid: sello del middleware de la peticion, para unir la linea del layout
 *    con la de la pagina. scope=page / since-mw: ver `line`.
 * Lo que hace streaming dentro de <Suspense> NO queda cubierto por ninguna linea.
 */
export const MW_START_HEADER = 'x-mw-start';
export const SSR_TIMING_LOG_MIN_MS = 1000;

export type SsrTimer = {
    measure<T>(name: string, fn: () => Promise<T>): Promise<T>;
    /**
     * Linea de log, o null si fue mas rapido que el umbral. Con `scope: 'page'`
     * (pagina, no layout) no se calcula `queue` (incluiria el tiempo del layout)
     * y se anade `since-mw`: ms desde que el middleware sello la peticion hasta
     * que la pagina devuelve su arbol.
     */
    line(route: string, mwStart: string | null | undefined, opts?: { scope?: 'page' }): string | null;
};

const NAME = /^[a-z][a-z0-9-]*$/;

export function createSsrTimer(now: () => number = () => performance.now(), wall: () => number = () => Date.now()): SsrTimer {
    const start = now();
    const wallStart = wall();
    const entries: Array<[string, number]> = [];
    return {
        async measure<T>(name: string, fn: () => Promise<T>): Promise<T> {
            if (!NAME.test(name)) throw new Error(`invalid ssr-timing name: ${name}`);
            const t0 = now();
            try {
                return await fn();
            } finally {
                entries.push([name, now() - t0]);
            }
        },
        line(route: string, mwStart: string | null | undefined, opts?: { scope?: 'page' }): string | null {
            const total = now() - start;
            const parsed = mwStart ? Number(mwStart) : Number.NaN;
            const stamped = Number.isFinite(parsed) && parsed > 0;
            const page = opts?.scope === 'page';
            const queue = stamped && !page ? Math.max(0, wallStart - parsed) : null;
            const sinceMw = stamped && page ? Math.max(0, wall() - parsed) : null;
            if (total < SSR_TIMING_LOG_MIN_MS && (queue ?? 0) < SSR_TIMING_LOG_MIN_MS) return null;
            const parts = entries.map(([name, ms]) => `${name}=${Math.round(ms)}`);
            if (queue !== null) parts.unshift(`queue=${Math.round(queue)}`);
            if (page) parts.unshift('scope=page');
            // rid: el sello del middleware (ms epoch), unico por peticion; es el
            // mismo en la linea del layout y en la de la pagina de esa peticion.
            if (stamped) parts.unshift(`rid=${Math.round(parsed)}`);
            if (sinceMw !== null) parts.push(`since-mw=${Math.round(sinceMw)}`);
            parts.push(`total=${Math.round(total)}`);
            // La ruta se limita a segmentos conocidos: nunca query ni ids.
            const safeRoute = route.replace(/[^a-z0-9/_-]/gi, '').slice(0, 60);
            return `[ssr-timing] ${safeRoute} ${parts.join(' ')} ms`;
        },
    };
}
