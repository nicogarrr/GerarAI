/**
 * Contexto de página explícito para el cerebro global (pastilla de página).
 *
 * El ticker viaja como TEXTO: la Company se resuelve en el backend dentro
 * del catálogo global; el contenido privado posterior se aísla por tenant.
 * El cliente nunca manda IDs de base de datos.
 *
 * Las etiquetas visibles viven en los diccionarios (brain.panel.pageSections.*),
 * patrón labels.ts: aquí queda la clave estable y el texto se resuelve por
 * locale. Antes el literal español viajaba hardcodeado y la pastilla se
 * pintaba en castellano incluso con English activado ("Viewing Inicio").
 */
import type { TranslateFn } from '../i18n/translate';
import type { TabKey } from '../research/research-views';

// El protocolo de Cerebro conserva tres focos de sección además de las pestañas.
export type BrainCompanyViewKey = TabKey | 'tesis' | 'finanzas' | 'seguimiento';

export type BrainPageView =
    | { kind: 'company'; tab: BrainCompanyViewKey }
    | { kind: 'portfolio'; tab: 'resumen' | 'riesgo' }
    | { kind: 'portfolio'; tab: 'inteligencia'; years: number };

export type BrainPageContext = {
    path: string;
    label: string | null;
    ticker: string | null;
    /** Selección de pantalla, no evidencia ni autorización para acceder a datos. */
    view?: BrainPageView;
};

type PageLabelKey = Extract<Parameters<TranslateFn>[0], `brain.panel.pageSections.${string}`>;

const SECTION_LABELS: Array<[RegExp, PageLabelKey]> = [
    [/^\/inicio/, 'brain.panel.pageSections.inicio'],
    [/^\/portfolio/, 'brain.panel.pageSections.portfolio'],
    [/^\/watchlist/, 'brain.panel.pageSections.watchlist'],
    [/^\/knowledge/, 'brain.panel.pageSections.knowledge'],
    [/^\/inversores/, 'brain.panel.pageSections.inversores'],
    [/^\/temas/, 'brain.panel.pageSections.temas'],
    [/^\/propicks/, 'brain.panel.pageSections.propicks'],
    [/^\/calendar/, 'brain.panel.pageSections.calendar'],
    [/^\/macro-calendar/, 'brain.panel.pageSections.macroCalendar'],
    [/^\/screener/, 'brain.panel.pageSections.screener'],
    [/^\/discover/, 'brain.panel.pageSections.discover'],
    [/^\/cuellos/, 'brain.panel.pageSections.cuellos'],
    [/^\/alerts/, 'brain.panel.pageSections.alerts'],
    [/^\/plan/, 'brain.panel.pageSections.plan'],
    [/^\/risk/, 'brain.panel.pageSections.risk'],
    [/^\/taxes/, 'brain.panel.pageSections.taxes'],
    [/^\/security/, 'brain.panel.pageSections.security'],
    [/^\/research/, 'brain.panel.pageSections.research'],
    [/^\/settings/, 'brain.panel.pageSections.settings'],
];

/** Rutas propias bajo /research: la ruta estática gana a [ticker] en el
 * router, así que NUNCA son la ficha de una empresa. Sin esta lista el
 * cerebro rotulaba /research/news como la empresa "NEWS" y pedía su ficha
 * al catálogo (auditoría v1.0, 2026-10-27). */
const RESEARCH_RESERVED_ROUTES: Array<[RegExp, PageLabelKey]> = [
    [/^\/screener\/fosos(?:\/|$)/i, 'brain.panel.pageSections.researchMoatRanking'],
    [/^\/research\/moat-ranking(?:\/|$)/i, 'brain.panel.pageSections.researchMoatRanking'],
    [/^\/research\/news(?:\/|$)/i, 'brain.panel.pageSections.researchNews'],
    [/^\/research\/sources(?:\/|$)/i, 'brain.panel.pageSections.researchSources'],
    [/^\/research\/assistant(?:\/|$)/i, 'brain.panel.pageSections.researchAssistant'],
];

const TICKER_RE = /^[A-Z0-9.\-]{1,20}$/;

/** Deriva el contexto de la ruta actual; null si la página no es identificable. */
export function brainPageContext(pathname: string | null, t: TranslateFn): BrainPageContext | null {
    if (!pathname) return null;
    for (const [pattern, key] of RESEARCH_RESERVED_ROUTES) {
        if (pattern.test(pathname)) {
            return { path: pathname, label: t(key), ticker: null };
        }
    }
    const research = pathname.match(/^\/research\/([A-Za-z0-9.\-]{1,20})(?:\/|$)/);
    if (research) {
        const ticker = research[1].toUpperCase();
        if (TICKER_RE.test(ticker)) {
            return { path: pathname, label: ticker, ticker };
        }
    }
    const stocks = pathname.match(/^\/stocks\/([A-Za-z0-9.\-]{1,20})(?:\/|$)/);
    if (stocks) {
        const ticker = stocks[1].toUpperCase();
        if (TICKER_RE.test(ticker)) {
            return { path: pathname, label: ticker, ticker };
        }
    }
    for (const [pattern, key] of SECTION_LABELS) {
        if (pattern.test(pathname)) {
            return { path: pathname, label: t(key), ticker: null };
        }
    }
    return null;
}

// Las URLs antiguas redirigen al canon antes de cargar la ficha. Este conjunto
// es el contrato de transporte, no todos los aliases ni módulos de Research.
const COMPANY_CHAT_TABS = {
    resumen: true, tesis: true, finanzas: true, valoracion: true, seguimiento: true, fuentes: true,
} satisfies Record<BrainCompanyViewKey, true>;

export function brainCompanyViewHref(ticker: string, tab: BrainCompanyViewKey) {
    const url = `/research/${encodeURIComponent(ticker)}`;
    if (tab === 'tesis') return `${url}?section=tesis-actual`;
    if (tab === 'finanzas') return `${url}?view=valoracion&section=financieros`;
    if (tab === 'seguimiento') return `${url}?view=fuentes&section=cambios`;
    return tab === 'resumen' ? url : `${url}?view=${tab}`;
}

interface ViewSearchParams {
    getAll(name: string): readonly string[];
}

function single(search: ViewSearchParams | null, key: string) {
    const values = search?.getAll(key) ?? [];
    return values.length <= 1 ? values[0] : null;
}

/** Proyeccion opt-in solo para chat general: no transmite URL de búsqueda,
 * otros filtros, formularios, ni información que esté renderizada en la página. */
export function brainPageView(page: BrainPageContext | null, search: ViewSearchParams | null): BrainPageView | undefined {
    if (!page) return undefined;
    const { path, ticker } = page;
    if (ticker && TICKER_RE.test(ticker) && path === `/research/${ticker}`) {
        const view = single(search, 'view');
        // Solo pares canónicos, con destinos conocidos de la migración. No
        // transmite el fragmento, filtros o contenido arbitrario al backend.
        const section = single(search, 'section');
        if (view === undefined && section === 'tesis-actual') return { kind: 'company', tab: 'tesis' };
        if (view === 'valoracion' && section === 'financieros') return { kind: 'company', tab: 'finanzas' };
        if (view === 'fuentes' && section === 'cambios') return { kind: 'company', tab: 'seguimiento' };
        if (view === undefined) return { kind: 'company', tab: 'resumen' };
        return view !== null && Object.hasOwn(COMPANY_CHAT_TABS, view) ? { kind: 'company', tab: view as BrainCompanyViewKey } : undefined;
    }
    if (path === '/portfolio') {
        const tab = single(search, 'tab');
        return tab === undefined || tab === 'resumen' ? { kind: 'portfolio', tab: 'resumen' } : undefined;
    }
    if (path === '/risk') return { kind: 'portfolio', tab: 'riesgo' };
    if (path === '/portfolio/intelligence') {
        const years = single(search, 'years');
        if (years === null) return undefined;
        // Misma normalización que la página: su defecto es 5, tope 20.
        const bounded = Math.max(1, Math.min(20, Number(years) || 5));
        return Number.isSafeInteger(bounded) ? { kind: 'portfolio', tab: 'inteligencia', years: bounded } : undefined;
    }
    return undefined;
}
