/**
 * F308: el índice de research pintaba las ~2115 empresas del registro en una
 * sola página (HTML enorme, sin filtro ni paginación). El filtro por texto, el
 * ámbito («Mis empresas» / «Valorables» / «Todas»), el orden y la paginación se
 * resuelven en el servidor desde searchParams (?q=, ?scope=, ?sort=, ?page=) y
 * este helper concentra la lógica para probarla de verdad.
 *
 * El tamaño de página casa con el tope de detalle de tesis del índice: cada
 * fila visible pide su snapshot en la llamada batch, así ninguna tarjeta
 * visible sale sin su detalle por recorte silencioso.
 */
export const RESEARCH_INDEX_PAGE_SIZE = 20;

export type ResearchIndexItem = {
    ticker: string;
    name: string;
};

/** Ámbito del índice. «mine» es el defecto: cartera + watchlist. */
export type ResearchIndexScope = 'mine' | 'valuable' | 'all';

/** Orden del índice; «relevance» conserva tesis > cartera > watchlist > resto. */
export type ResearchIndexSort = 'relevance' | 'margin' | 'valuation' | 'coverage';

const SCOPES: readonly ResearchIndexScope[] = ['mine', 'valuable', 'all'];
const SORTS: readonly ResearchIndexSort[] = ['relevance', 'margin', 'valuation', 'coverage'];

/** Filtro por ticker o nombre, sin distinción de mayúsculas. */
export function filterResearchIndex<T extends ResearchIndexItem>(items: T[], query: string): T[] {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
        (item) => item.ticker.toLowerCase().includes(q) || (item.name ?? '').toLowerCase().includes(q),
    );
}

export type ResearchIndexScopeContext = {
    portfolioTickers: ReadonlySet<string>;
    watchlistTickers: ReadonlySet<string>;
    valuableTickers: ReadonlySet<string>;
};

function normalizeTicker(ticker: string): string {
    return ticker.trim().toUpperCase();
}

/** ¿La empresa cae en el ámbito pedido? Normaliza el ticker. */
export function researchIndexInScope(
    ticker: string,
    scope: ResearchIndexScope,
    context: ResearchIndexScopeContext,
): boolean {
    if (scope === 'all') return true;
    const normalized = normalizeTicker(ticker);
    if (scope === 'valuable') return context.valuableTickers.has(normalized);
    return context.portfolioTickers.has(normalized) || context.watchlistTickers.has(normalized);
}

export function filterResearchIndexScope<T extends ResearchIndexItem>(
    items: T[],
    scope: ResearchIndexScope,
    context: ResearchIndexScopeContext,
): T[] {
    if (scope === 'all') return items;
    return items.filter((item) => researchIndexInScope(item.ticker, scope, context));
}

export type ResearchIndexSortable = {
    ticker: string;
    /** Posición en el orden por relevancia; menor = antes. */
    relevance: number;
    /** Margen (V-P)/V; null = sin margen con convención conocida. */
    marginValue: number | null;
    /** Rating visible de la tesis; null = sin rating publicable. */
    rating: string | null;
    /** Score de capas 0..100; null = sin lectura. */
    coverage: number | null;
};

/** Ratings de recomendación/valoración de mejor a peor para el orden «valoración». */
const RATING_ORDER = [
    'attractive',
    'cheap',
    'buy',
    'accumulate',
    'overweight',
    'hold',
    'watch',
    'underweight',
    'trim',
    'sell',
    'avoid',
] as const;

function ratingRank(rating: string | null): number {
    if (!rating) return Number.POSITIVE_INFINITY;
    const index = RATING_ORDER.indexOf(rating as (typeof RATING_ORDER)[number]);
    return index === -1 ? RATING_ORDER.length : index;
}

/** Comparador estable: los valores ausentes van al final, nunca al principio. */
export function compareResearchIndexRows(
    left: ResearchIndexSortable,
    right: ResearchIndexSortable,
    sort: ResearchIndexSort,
): number {
    const byTicker = () => left.ticker.localeCompare(right.ticker, 'es');
    const byRelevance = () => left.relevance - right.relevance;
    if (sort === 'margin') {
        if (left.marginValue !== right.marginValue) {
            if (left.marginValue === null) return 1;
            if (right.marginValue === null) return -1;
            return right.marginValue - left.marginValue;
        }
        return byRelevance() || byTicker();
    }
    if (sort === 'valuation') {
        const leftRank = ratingRank(left.rating);
        const rightRank = ratingRank(right.rating);
        if (leftRank !== rightRank) return leftRank - rightRank;
        if (left.marginValue !== right.marginValue) {
            if (left.marginValue === null) return 1;
            if (right.marginValue === null) return -1;
            return right.marginValue - left.marginValue;
        }
        return byRelevance() || byTicker();
    }
    if (sort === 'coverage') {
        if (left.coverage !== right.coverage) {
            if (left.coverage === null) return 1;
            if (right.coverage === null) return -1;
            return right.coverage - left.coverage;
        }
        return byRelevance() || byTicker();
    }
    return byRelevance() || byTicker();
}

/** Ordena sin mutar la entrada; los empates conservan la relevancia y el ticker. */
export function sortResearchIndex<T extends ResearchIndexSortable>(
    rows: readonly T[],
    sort: ResearchIndexSort,
): T[] {
    return [...rows].sort((left, right) => compareResearchIndexRows(left, right, sort));
}

export type ResearchIndexSlice<T> = {
    /** Filas de la página pedida (ya acotada al rango válido). */
    rows: T[];
    /** Página efectiva, 1-based y acotada entre 1 y `pages`. */
    page: number;
    /** Número total de páginas (al menos 1, aunque no haya filas). */
    pages: number;
    /** Coincidencias tras el filtro. */
    total: number;
    /** Posición 1-based de la primera fila visible (0 si no hay filas). */
    from: number;
    /** Posición de la última fila visible (inclusive). */
    to: number;
};

export function paginateResearchIndex<T>(
    items: T[],
    requestedPage: number,
    pageSize: number = RESEARCH_INDEX_PAGE_SIZE,
): ResearchIndexSlice<T> {
    const total = items.length;
    const pages = Math.max(1, Math.ceil(total / pageSize));
    const page = Math.min(Math.max(1, requestedPage), pages);
    const start = (page - 1) * pageSize;
    const rows = items.slice(start, start + pageSize);
    return { rows, page, pages, total, from: total === 0 ? 0 : start + 1, to: start + rows.length };
}

/**
 * searchParams puede repetir una clave (?q=A&q=B) y Next la entrega como
 * array; sin normalizar, un .trim() sobre el array rompe la página entera.
 * Se toma el primer valor, como hace el navegador al preseleccionar inputs.
 */
export function firstSearchParam(raw: string | string[] | undefined): string {
    const value = Array.isArray(raw) ? raw[0] : raw;
    return typeof value === 'string' ? value : '';
}

/** searchParams.page llega como string; cualquier cosa rara cae a la página 1. */
export function parseIndexPage(raw: string | undefined): number {
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : 1;
}

/**
 * Buscador y orden solo se pintan si pueden cambiar algo: con el ámbito
 * vacío (0 empresas en «Mis empresas» o 0 valorables) y sin búsqueda, esos
 * controles sobre el estado vacío son ruido que sugiere que hay algo que
 * filtrar. Con búsqueda activa se conservan para poder corregirla o
 * quitarla, y las pestañas de ámbito quedan siempre como salida.
 * `scopedCount` es el recuento del ámbito antes de aplicar la búsqueda.
 */
export function researchIndexShowsControls(scopedCount: number, query: string): boolean {
    return scopedCount > 0 || query.trim() !== '';
}

/** Ámbito inválido o ausente cae al defecto prudente: «Mis empresas». */
export function parseResearchIndexScope(raw: string | undefined): ResearchIndexScope {
    const value = (raw ?? '').trim().toLowerCase();
    return SCOPES.includes(value as ResearchIndexScope) ? (value as ResearchIndexScope) : 'mine';
}

/** Orden inválido o ausente cae a la relevancia histórica. */
export function parseResearchIndexSort(raw: string | undefined): ResearchIndexSort {
    const value = (raw ?? '').trim().toLowerCase();
    return SORTS.includes(value as ResearchIndexSort) ? (value as ResearchIndexSort) : 'relevance';
}

/**
 * Enlace del índice conservando filtro, ámbito y orden. Los valores por
 * defecto (mis empresas + relevancia + página 1) no ensucian la URL.
 */
export function researchIndexHref(
    query: string,
    page: number,
    scope: ResearchIndexScope = 'mine',
    sort: ResearchIndexSort = 'relevance',
): string {
    const params = new URLSearchParams();
    const q = query.trim();
    if (q) params.set('q', q);
    if (scope !== 'mine') params.set('scope', scope);
    if (sort !== 'relevance') params.set('sort', sort);
    if (page > 1) params.set('page', String(page));
    const qs = params.toString();
    return qs ? `/research?${qs}` : '/research';
}
