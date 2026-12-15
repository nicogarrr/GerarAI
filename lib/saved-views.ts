/**
 * Vistas guardadas/compartibles: el estado de screener, watchlist, Inicio
 * (dashboard) y comparador ya vive en la URL (?vista=, ?sort=&dir=,
 * ?symbols=…), pero no había forma de copiar ese enlace ni de guardar la
 * vista con nombre para volver a ella. Aquí va la lógica pura: normalizar
 * la URL (orden estable, sin parámetros sensibles ni valores por defecto),
 * validar lo guardado en el navegador y decidir la mejor celda de una fila
 * del comparador. Sin datos nuevos: solo estado de navegación.
 */

export type SavedViewScope = 'screener' | 'watchlist' | 'dashboard' | 'comparador';

export type SavedView = {
    id: string;
    name: string;
    scope: SavedViewScope;
    /** Ruta interna normalizada, p. ej. /watchlist?dir=desc&sort=pe */
    href: string;
    createdAt: number;
};

export const SAVED_VIEWS_KEY = 'gerarai:saved-views:v1';
export const SAVED_VIEWS_MAX_PER_SCOPE = 12;
export const SAVED_VIEW_NAME_MAX = 60;

/** Rutas que una vista guardada puede abrir (nunca URL externa ni //host). */
const SCOPE_PATHS: Record<SavedViewScope, readonly string[]> = {
    screener: ['/screener', '/screener/fosos', '/screeners'],
    watchlist: ['/watchlist'],
    dashboard: ['/inicio', '/'],
    comparador: ['/comparador'],
};

/** Parámetros que jamás viajan en un enlace compartido ni se guardan. */
const SENSITIVE_PARAMS = new Set([
    'token', 'access_token', 'refresh_token', 'password', 'secret',
    'auth', 'code', 'session', 'api_key', 'apikey', 'key',
]);

/** Valores que equivalen a no llevar el parámetro. */
const DEFAULT_PARAMS: Record<string, string> = { page: '1', pagina: '1' };

export function scopeForPath(pathname: string): SavedViewScope | null {
    for (const [scope, paths] of Object.entries(SCOPE_PATHS) as [SavedViewScope, readonly string[]][]) {
        if (paths.includes(pathname)) return scope;
    }
    return null;
}

/**
 * Normaliza ruta+query a una forma canónica compartible: parámetros
 * ordenados, vacíos y por defecto fuera, sensibles fuera. Devuelve null si
 * la ruta no es de una superficie con vistas guardables.
 */
export function normalizeViewHref(pathname: string, search: string): string | null {
    if (!scopeForPath(pathname)) return null;
    const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
    const kept: [string, string][] = [];
    for (const [name, value] of params.entries()) {
        const clean = value.trim();
        if (!clean) continue;
        if (SENSITIVE_PARAMS.has(name.toLowerCase())) continue;
        if (DEFAULT_PARAMS[name] === clean) continue;
        kept.push([name, clean]);
    }
    kept.sort(([a, av], [b, bv]) => a.localeCompare(b) || av.localeCompare(bv));
    const query = new URLSearchParams(kept).toString();
    return query ? `${pathname}?${query}` : pathname;
}

/** Enlace absoluto para copiar/pegar fuera de la app. */
export function shareableViewUrl(origin: string, href: string): string {
    return `${origin.replace(/\/+$/, '')}${href}`;
}

export function cleanSavedViewName(name: string): string {
    return name.replace(/\s+/g, ' ').trim().slice(0, SAVED_VIEW_NAME_MAX);
}

function isSavedView(value: unknown): value is SavedView {
    if (!value || typeof value !== 'object') return false;
    const view = value as Partial<SavedView>;
    if (typeof view.id !== 'string' || !view.id) return false;
    if (typeof view.name !== 'string' || !cleanSavedViewName(view.name)) return false;
    if (typeof view.scope !== 'string' || !(view.scope in SCOPE_PATHS)) return false;
    if (typeof view.href !== 'string' || view.href.includes('\\')) return false;
    if (typeof view.createdAt !== 'number' || !Number.isFinite(view.createdAt)) return false;
    // La href guardada debe seguir siendo una vista válida de su ámbito:
    // un localStorage manipulado no puede sembrar rutas arbitrarias.
    const [pathname, search = ''] = view.href.split('?', 2);
    return scopeForPath(pathname) === view.scope
        && normalizeViewHref(pathname, search) === view.href;
}

/** Lee la lista guardada tolerando JSON corrupto o de otra versión. */
export function parseSavedViews(raw: string | null): SavedView[] {
    if (!raw) return [];
    try {
        const parsed: unknown = JSON.parse(raw);
        if (!Array.isArray(parsed)) return [];
        const seen = new Set<string>();
        return parsed.filter(isSavedView).filter((view) => {
            if (seen.has(view.href)) return false;
            seen.add(view.href);
            return true;
        });
    } catch {
        return [];
    }
}

/**
 * Añade (o renombra, si la misma vista ya existía) y recorta a las más
 * recientes por ámbito. Devuelve la lista completa, recientes primero.
 */
export function addSavedView(views: readonly SavedView[], view: SavedView): SavedView[] {
    const name = cleanSavedViewName(view.name);
    if (!name || !isSavedView({ ...view, name })) return [...views];
    const rest = views.filter((row) => row.href !== view.href);
    const merged = [{ ...view, name }, ...rest];
    const perScope = new Map<SavedViewScope, number>();
    return merged.filter((row) => {
        const count = (perScope.get(row.scope) ?? 0) + 1;
        perScope.set(row.scope, count);
        return count <= SAVED_VIEWS_MAX_PER_SCOPE;
    });
}

export function removeSavedView(views: readonly SavedView[], id: string): SavedView[] {
    return views.filter((view) => view.id !== id);
}

type StorageLike = Pick<Storage, 'getItem' | 'setItem'>;

function defaultStorage(): StorageLike | null {
    try {
        return typeof window === 'undefined' ? null : window.localStorage;
    } catch {
        return null;
    }
}

export function loadSavedViews(storage: StorageLike | null = defaultStorage()): SavedView[] {
    try {
        return parseSavedViews(storage?.getItem(SAVED_VIEWS_KEY) ?? null);
    } catch {
        return [];
    }
}

/** Read before writing so a failed read cannot erase lists from other views. */
export function updateSavedViews(
    update: (views: SavedView[]) => SavedView[],
    storage: StorageLike | null = defaultStorage(),
): SavedView[] | null {
    if (!storage) return null;
    try {
        const views = update(parseSavedViews(storage.getItem(SAVED_VIEWS_KEY)));
        storage.setItem(SAVED_VIEWS_KEY, JSON.stringify(views));
        return views;
    } catch {
        return null;
    }
}

/** Href canónica del comparador para una selección (orden = el elegido). */
export function compareHref(symbols: readonly string[]): string {
    const clean = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))];
    return clean.length ? `/comparador?symbols=${encodeURIComponent(clean.join(','))}` : '/comparador';
}

/**
 * Índices de la mejor celda de una fila del comparador. Solo hay «mejor»
 * con al menos dos valores finitos y no todos iguales: con un dato o con
 * empate total, destacar sería inventar una ventaja que no existe.
 */
export function bestCompareIndices(
    values: readonly (number | null)[],
    direction: 'higher' | 'lower',
): number[] {
    const finite = values
        .map((value, index) => ({ value, index }))
        .filter((row): row is { value: number; index: number } =>
            typeof row.value === 'number' && Number.isFinite(row.value));
    if (finite.length < 2) return [];
    const best = direction === 'higher'
        ? Math.max(...finite.map((row) => row.value))
        : Math.min(...finite.map((row) => row.value));
    const winners = finite.filter((row) => row.value === best);
    return winners.length === finite.length ? [] : winners.map((row) => row.index);
}
