/**
 * Último dato bueno: capa genérica para las pantallas que dependen del
 * motor de análisis.
 *
 * Cuando una pantalla motor cae (motor desconectado, error, vacío o
 * lectura que vence su plazo) se sirve la última instantánea BUENA de esa
 * misma ruta, fechada, en vez de una pantalla de error o en blanco. La
 * instantánea vive solo en memoria de la pestaña, dentro del alcance
 * privado por usuario (`lib/auth/private-view-cache.ts`): nunca se
 * escribe en localStorage/sessionStorage, se revoca al cerrar sesión y
 * una cuenta no puede ver la copia de otra. Sin copia válida se pinta el
 * estado de error de siempre, con su reintento: no se inventa dato.
 *
 * Solo se guarda contenido clasificado como bueno y completo. Una
 * pantalla degradada, vacía, en carga o parcial (sección caída dentro de
 * una página con datos) nunca pisa la última copia entera.
 *
 * La capa tiene dos mitades reutilizables:
 *  - `resolveWithLastGood`: para lecturas de datos (promesas) con plazo
 *    corto; si la lectura vence, falla o vuelve vacía, resuelve con la
 *    última copia buena fechada.
 *  - Clasificación + instantánea de pantalla (`classifyScreenState`,
 *    `sanitizeSnapshotHtml`), que usa `components/cache/LastGoodScreen`
 *    para cubrir las pantallas servidor sin tocar sus lecturas ni el
 *    backend.
 */

/** Plazo corto tras el que una lectura/carga se declara vencida. */
export const LAST_GOOD_TIMEOUT_MS = 8_000;

/** Vida de una instantánea dentro de la sesión (siempre fechada). */
export const LAST_GOOD_TTL_MS = 2 * 60 * 60_000;

/** Techo por instantánea: una ficha enorme no debe comerse la pestaña. */
export const MAX_LAST_GOOD_HTML_CHARS = 900_000;

/** Pantallas motor cubiertas. Fuera de esta lista no se captura nada. */
export const LAST_GOOD_SCREENS = [
    { id: 'screener', prefixes: ['/screener', '/screeners'] },
    { id: 'propicks', prefixes: ['/propicks'] },
    { id: 'insider', prefixes: ['/insider'] },
    { id: 'watchlist', prefixes: ['/watchlist'] },
    { id: '13f', prefixes: ['/ownership', '/inversores'] },
    { id: 'temas', prefixes: ['/temas'] },
    { id: 'cuellos', prefixes: ['/cuellos'] },
    { id: 'noticias', prefixes: ['/research/news'] },
    { id: 'recomendaciones', prefixes: ['/recomendaciones'] },
    { id: 'track-record', prefixes: ['/track-record'] },
    { id: 'biblioteca', prefixes: ['/knowledge'] },
    { id: 'ficha', prefixes: ['/research/', '/stocks/'] },
    { id: 'comunidad', prefixes: ['/comunidad'] },
    { id: 'macro', prefixes: ['/macro-calendar', '/mercados'] },
    { id: 'cripto', prefixes: ['/cripto'] },
    { id: 'resumenes', prefixes: ['/resumenes'] },
] as const;

export type LastGoodScreenId = (typeof LAST_GOOD_SCREENS)[number]['id'];

/**
 * Rutas que esta capa no toca nunca (cartera, alertas, DCA, calendario,
 * acciones corporativas, impuestos y ajustes tienen sus propios frentes).
 * Se comprueban antes que el registro, aunque un prefijo coincidiera.
 */
const EXCLUDED_PREFIXES = [
    '/portfolio',
    '/alerts',
    '/dca',
    '/calendar',
    '/corporate-actions',
    '/taxes',
    '/settings',
    '/research/assistant',
    '/research/sources',
    '/research/moat-ranking',
];

function matchesPrefix(pathname: string, prefix: string): boolean {
    if (prefix.endsWith('/')) return pathname.startsWith(prefix);
    return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/**
 * Pantalla motor de una ruta, o null si la ruta no está cubierta o está
 * excluida. La query importa solo para excluir la pestaña DCA embebida
 * en /propicks: esa vista es de DCA, no de ProPicks.
 */
export function screenForPathname(
    pathname: string | null | undefined,
    search = '',
): LastGoodScreenId | null {
    if (!pathname) return null;
    if (EXCLUDED_PREFIXES.some((prefix) => matchesPrefix(pathname, prefix))) return null;
    if (pathname === '/propicks' && /(?:^|[?&])tab=dca(?:&|$)/.test(search)) return null;
    // El prefijo más largo manda: /research/news es noticias, no ficha.
    let best: { id: LastGoodScreenId; length: number } | null = null;
    for (const screen of LAST_GOOD_SCREENS) {
        for (const prefix of screen.prefixes) {
            if (matchesPrefix(pathname, prefix) && (!best || prefix.length > best.length)) {
                best = { id: screen.id, length: prefix.length };
            }
        }
    }
    return best?.id ?? null;
}

/** Clave dentro del alcance privado: pantalla + ruta exacta con query. */
export function lastGoodKey(screen: LastGoodScreenId, route: string): `last-good:${string}` {
    return `last-good:${screen}:${route}`;
}

/** Identidad que acredita el resultado renderizado, no el estado del router. */
export function lastGoodRouteEvidence(pathname: string, entries: Iterable<readonly [string, string]>): string {
    const params = new URLSearchParams();
    for (const [key, value] of entries) params.append(key, value);
    // Next entrega las claves al servidor agrupadas; conserva el orden de
    // valores repetidos, pero no exijas el mismo orden entre claves distintas.
    params.sort();
    const query = params.toString();
    return query ? `${pathname}?${query}` : pathname;
}

export type LastGoodSnapshot = {
    v: 1;
    screen: LastGoodScreenId;
    route: string;
    /** ISO de cuándo se capturó la copia buena. Siempre se muestra. */
    savedAt: string;
    /** HTML saneado, de solo lectura (sin formularios ni botones). */
    html: string;
    textLength: number;
};

const SCREEN_IDS = new Set<string>(LAST_GOOD_SCREENS.map((screen) => screen.id));

/** Una copia corrupta o con otra forma se descarta entera. */
export function isLastGoodSnapshot(value: unknown): value is LastGoodSnapshot {
    if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
    const entry = value as Record<string, unknown>;
    return (
        entry.v === 1 &&
        typeof entry.screen === 'string' &&
        SCREEN_IDS.has(entry.screen) &&
        typeof entry.route === 'string' &&
        entry.route.startsWith('/') &&
        typeof entry.savedAt === 'string' &&
        Number.isFinite(Date.parse(entry.savedAt)) &&
        typeof entry.html === 'string' &&
        entry.html.length > 0 &&
        entry.html.length <= MAX_LAST_GOOD_HTML_CHARS &&
        typeof entry.textLength === 'number' &&
        entry.textLength >= 120
    );
}

export type ScreenState = 'good' | 'degraded' | 'empty' | 'loading' | 'partial';

const ERROR_PHRASES = [
    'motor de análisis desconectado',
    'analysis engine disconnected',
    'no está disponible ahora mismo',
    'is not available right now',
    'el motor no responde',
    'engine is not responding',
    'no se pudo cargar',
    'no se ha podido cargar',
    'could not load',
    'failed to load',
    'error al cargar',
    'sin conexión con el servidor',
    'tarda demasiado en cargar',
    'taking too long to load',
    'servicio no disponible',
    'service unavailable',
];

/**
 * Clasifica lo que una pantalla está pintando. `partial` es una página
 * con datos pero con una sección caída: ni se guarda (pisaría la copia
 * entera) ni se sustituye (el resto es dato vivo).
 */
export function classifyScreenState(input: {
    text: string;
    hasBackendOffline?: boolean;
    hasAlert?: boolean;
    isBusy?: boolean;
    isPageBusy?: boolean;
}): ScreenState {
    const text = input.text.replace(/\s+/g, ' ').trim().toLowerCase();
    const length = text.length;
    if (input.hasBackendOffline) return 'degraded';
    // La página se declara en carga aunque su esqueleto tenga mucho texto.
    if (input.isPageBusy) return 'loading';
    if (ERROR_PHRASES.some((phrase) => text.includes(phrase))) {
        return length < 1600 ? 'degraded' : 'partial';
    }
    if (length < 40) return input.isBusy ? 'loading' : 'empty';
    if (input.isBusy && length < 600) return 'loading';
    if (length < 300 && (text.includes('cargando') || text.includes('loading'))) return 'loading';
    if (input.hasAlert && length < 800) return 'degraded';
    if (length < 120) return 'empty';
    return 'good';
}

/** Solo lo bueno y completo se guarda. */
export function shouldSaveSnapshot(state: ScreenState): boolean {
    return state === 'good';
}

/**
 * Se sirve la copia ante caída o vacío. En carga solo tras vencer el
 * plazo corto: antes, el esqueleto de siempre tiene su oportunidad.
 */
export function shouldServeSnapshot(state: ScreenState, loadTimedOut = false): boolean {
    if (state === 'degraded' || state === 'empty') return true;
    return state === 'loading' && loadTimedOut;
}

const REMOVED_TAGS = new Set([
    'SCRIPT', 'IFRAME', 'OBJECT', 'EMBED', 'FORM', 'INPUT', 'SELECT',
    'TEXTAREA', 'BUTTON', 'VIDEO', 'AUDIO', 'CANVAS', 'LINK', 'META',
    'BASE', 'TITLE', 'NOSCRIPT',
]);

/**
 * Deja la instantánea en solo lectura: fuera formularios, botones y
 * cualquier cosa ejecutable o con manejadores; los enlaces de navegación
 * se conservan (seguir a una ficha desde la copia es útil y seguro).
 * Los `id` se retiran para no duplicar los de la página viva oculta.
 */
export function sanitizeSnapshotHtml(html: string, doc: Document): string {
    const template = doc.createElement('template');
    template.innerHTML = html;
    const root = template.content;
    root.querySelectorAll('[data-last-good-ui]').forEach((node) => node.remove());
    for (const element of Array.from(root.querySelectorAll('*'))) {
        if (REMOVED_TAGS.has(element.tagName)) {
            element.remove();
            continue;
        }
        for (const attr of Array.from(element.attributes)) {
            const name = attr.name.toLowerCase();
            const value = attr.value.trim().toLowerCase();
            if (
                name.startsWith('on') ||
                name === 'id' ||
                name === 'formaction' ||
                name === 'xlink:href' ||
                ((name === 'href' || name === 'src') &&
                    (value.startsWith('javascript:') || value.startsWith('data:text/html')))
            ) {
                element.removeAttribute(attr.name);
            }
        }
    }
    const holder = doc.createElement('div');
    holder.appendChild(root.cloneNode(true));
    return holder.innerHTML;
}

export class LastGoodTimeoutError extends Error {
    constructor(timeoutMs: number) {
        super(`Sin respuesta en ${Math.round(timeoutMs / 1000)} s`);
        this.name = 'LastGoodTimeoutError';
    }
}

export type LastGoodResult<T> = {
    data: T;
    source: 'live' | 'last-good';
    /** Fecha de la copia cuando `source` es `last-good`. */
    savedAt?: string;
    /** Por qué no se sirvió dato vivo, si fue el caso. */
    failure?: 'timeout' | 'error' | 'empty';
};

/**
 * Lectura con plazo corto y último dato bueno: si `load` responde bien
 * (y `isGood` lo acepta) se guarda como nueva copia y se devuelve vivo;
 * si vence el plazo, falla o vuelve vacío, se devuelve la última copia
 * buena fechada. Sin copia, el fallo se propaga tal cual (o el vacío
 * vivo, para que la pantalla pinte su estado vacío honesto).
 */
export async function resolveWithLastGood<T>(options: {
    load: () => Promise<T>;
    read: () => { data: T; savedAt: string } | null;
    write?: (data: T) => void;
    timeoutMs?: number;
    isGood?: (data: T) => boolean;
}): Promise<LastGoodResult<T>> {
    const timeoutMs = options.timeoutMs ?? LAST_GOOD_TIMEOUT_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = options.load();
    // Si el plazo vence primero, un rechazo tardío no debe quedar suelto.
    load.catch(() => undefined);
    try {
        const data = await Promise.race([
            load,
            new Promise<never>((_, reject) => {
                timer = setTimeout(() => reject(new LastGoodTimeoutError(timeoutMs)), timeoutMs);
            }),
        ]);
        if (options.isGood && !options.isGood(data)) {
            const snapshot = options.read();
            if (snapshot) {
                return { data: snapshot.data, source: 'last-good', savedAt: snapshot.savedAt, failure: 'empty' };
            }
            return { data, source: 'live', failure: 'empty' };
        }
        options.write?.(data);
        return { data, source: 'live' };
    } catch (error) {
        const snapshot = options.read();
        if (snapshot) {
            return {
                data: snapshot.data,
                source: 'last-good',
                savedAt: snapshot.savedAt,
                failure: error instanceof LastGoodTimeoutError ? 'timeout' : 'error',
            };
        }
        throw error;
    } finally {
        if (timer) clearTimeout(timer);
    }
}
