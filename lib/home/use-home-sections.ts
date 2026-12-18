'use client';
import { useEffect, useRef, useState } from 'react';
import {
    DCF_CANDIDATE_LIMIT,
    summarizeDcfProbe,
    compareOpportunities,
    type DcfScope,
} from '@/lib/overview/dcf-candidates';
import type { PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { readCachedPortfolio, writeCachedPortfolio } from '@/lib/home/portfolio-cache';
import { readCachedWatchlist, writeCachedWatchlist } from '@/lib/home/watchlist-cache';
import { readCachedAlerts, writeCachedAlerts } from '@/lib/home/alerts-cache';
import {
    getHomeOpportunities,
    type HomeOpportunity,
    type HomeWatchlistItem,
    type HomeWatchlistPreview,
} from '@/lib/actions/home-overview.actions';
import { sectionErrorKey } from '@/lib/section-error';
import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { AlertChannelSummary } from '@/lib/alerts/channel-status';
import type { OpenAlertsCount } from '@/lib/alerts/badge';
import {
    isAlertsSection,
    isPortfolioSection,
    isThesisSection,
    isWatchlistSection,
    readHomeSection,
    type HomeAlertRule,
    type HomeAlerts,
} from '@/lib/home/read-section';
import { visitedTickers } from '@/lib/research/visit-baseline';

/**
 * Estado de página de /inicio: las seis lecturas por sección en un solo
 * hook (auditoria-3, hueco P1 nº 10, §2.1.3).
 *
 * Antes cada sección gestionaba su propia lectura dentro de
 * PersonalizedOverview (seis useEffect + ~20 useState repartidos por el
 * componente, cada uno con su loading/error/reintento). El comportamiento
 * es el mismo, movido aquí sin cambiarlo: una petición por sección en
 * paralelo a sus route handlers (app/api/home/*), reintento por sección,
 * último dato bueno de cartera guardado y descarte de respuestas tardías
 * al cambiar de cuenta. El componente queda como presentación + dynamic()
 * de las secciones bajo el pliegue.
 */

/** El universo del screener es todo lo que devuelve /api/screeners/real por
 *  encima de este market cap. La tarjeta solo prueba las primeras
 *  DCF_CANDIDATE_LIMIT candidatas y lo dice (F65): no puede hablar en nombre
 *  de todo el universo. Antes se filtraba por `sector: 'Technology'`
 *  (duplicaba /screener?sector=Technology sin decirlo). */
export const MIN_MARKET_CAP = 10_000_000_000;

/** La watchlist del inicio es una MIRADA: 3 filas y el resto vive en
 *  /watchlist, que es la página de la lista completa. Antes pintaba 5 filas
 *  sin decir cuántas quedaban fuera. */
const WATCHLIST_PREVIEW_LIMIT = 3;

/**
 * Secciones de reintento independientes: pulsar «Reintentar» en la tarjeta de
 * alertas ya no vuelve a pedir cartera, watchlist y los DCF (antes bastaba un
 * fallo de índices para relanzar las ~23 llamadas del inicio).
 */
export type SectionKey = 'portfolio' | 'alerts' | 'watchlist' | 'opportunities' | 'thesis';

const EMPTY_RETRY_TOKENS: Record<SectionKey, number> = {
    portfolio: 0,
    alerts: 0,
    watchlist: 0,
    opportunities: 0,
    thesis: 0,
};

export type VisitState = { status: 'pending' | 'ok' | 'unavailable'; tickers: string[] };

/** Envuelve una lectura para que un fallo aislado no tumbe la sección: el
 *  resultado llega siempre con su mensaje de error al lado. */
function settle<T>(promise: Promise<T>, fallback: T): Promise<{ data: T; error: string | null }> {
    return promise
        .then((data) => ({ data, error: null as string | null }))
        .catch((error) => ({ data: fallback, error: sectionErrorKey(error) }));
}

// UNA petición por sección a sus route handlers (app/api/home/*), primera
// carga y reintento por el mismo GET validado: readHomeSection aplica
// esquema por sección, presupuesto de 8 s y error tipado, y aborta la
// lectura al desmontar o cambiar de cuenta. Las server actions de un
// cliente se ejecutan en serie y el POST agrupado anterior devolvía las
// tres secciones a la vez: la más rápida esperaba a la más lenta (cartera
// lista a los 64 ms, respuesta a los 344 ms por la watchlist; medido en
// prod, 11-nov-2026). Los fetch a route handlers corren EN PARALELO y cada
// sección pinta en cuanto llega. Oportunidades sigue aparte (sondeo DCF
// ~7 s, debajo del pliegue, vía server action propia).

export interface HomeSections {
    portfolio: { summary: PortfolioSummary | null; loading: boolean; error: string | null; staleAt: string | null };
    alerts: { rules: HomeAlertRule[]; total: number; triggered: TriggeredAlertDelivery[]; channels: AlertChannelSummary | null; openCount: OpenAlertsCount | null; loading: boolean; error: string | null; staleAt: string | null };
    watchlist: { items: HomeWatchlistItem[]; total: number; loading: boolean; error: string | null; staleAt: string | null };
    opportunities: { items: HomeOpportunity[]; dcfScope: DcfScope | null; loading: boolean; error: string | null };
    /** undefined = leyendo; null = N/D (fallo o presupuesto agotado); array = tesis guardadas. */
    thesisTickers: string[] | null | undefined;
    visited: VisitState;
    retrySection: (section: SectionKey) => void;
    /** Reintento manual en curso por sección: el botón se ve reintentando. */
    retrying: Record<SectionKey, boolean>;
}

/**
 * Qué lecturas consume algún bloque visible. Una sección que ningún bloque
 * visible pinta no se pide: antes Inicio lanzaba las cinco lecturas siempre,
 * también con vistas guardadas sin esos bloques (tesis u oportunidades
 * ocultas), y ese trabajo competía con cartera/alertas en el primer pintado.
 * Al mostrar el bloque en Personalizar, `enabled` cambia y la lectura arranca.
 */
export interface HomeSectionEnabled {
    portfolio: boolean;
    alerts: boolean;
    watchlist: boolean;
    opportunities: boolean;
    thesis: boolean;
}

const ALL_SECTIONS_ENABLED: HomeSectionEnabled = {
    portfolio: true,
    alerts: true,
    watchlist: true,
    opportunities: true,
    thesis: true,
};

/**
 * Tope de espera del sondeo de oportunidades: arranca en cuanto cartera,
 * alertas y watchlist han pintado (o a los 1,5 s si alguna se atasca, para
 * no encadenar la sección a una lectura lenta). El sondeo DCF es la lectura
 * más pesada de Inicio (screener + cotizaciones + valor justo por candidata,
 * ~7 s medidos en prod el 31-oct-2026) y lanzarlo a la vez que las secciones
 * del primer pantallazo les robaba backend y proveedores; su bloque va bajo
 * el pliegue y su fila de «Qué ha cambiado» aparece al llegar, como antes.
 */
const OPPORTUNITIES_GATE_CAP_MS = 1_500;

export function useHomeSections(userId: string, enabled: HomeSectionEnabled = ALL_SECTIONS_ENABLED): HomeSections {
    const [retryTokens, setRetryTokens] = useState<Record<SectionKey, number>>(EMPTY_RETRY_TOKENS);
    const [portfolioSummary, setPortfolioSummary] = useState<PortfolioSummary | null>(null);
    const lastGoodPortfolio = useRef<{ summary: PortfolioSummary; fetchedAt: string } | null>(null);
    const [watchlist, setWatchlist] = useState<HomeWatchlistItem[]>([]);
    const [watchlistTotal, setWatchlistTotal] = useState(0);
    const lastGoodWatchlist = useRef<{ preview: HomeWatchlistPreview; fetchedAt: string } | null>(null);
    // ISO del dato cacheado que se está mostrando (null = dato fresco del fetch).
    const [watchlistStaleAt, setWatchlistStaleAt] = useState<string | null>(null);
    /** Reintento manual en curso por sección: el botón «Reintentar» se ve
     *  reintentando (spinner + «Reintentando…») hasta que la lectura se
     *  resuelve. Se apaga en cada efecto al terminar su carga. */
    const [retrying, setRetrying] = useState<Record<SectionKey, boolean>>({
        portfolio: false,
        alerts: false,
        watchlist: false,
        opportunities: false,
        thesis: false,
    });
    const [alerts, setAlerts] = useState<HomeAlertRule[]>([]);
    // Total de reglas activas: el endpoint del inicio solo manda las 3 que se pintan.
    const [alertsTotal, setAlertsTotal] = useState(0);
    const [triggeredAlerts, setTriggeredAlerts] = useState<TriggeredAlertDelivery[]>([]);
    const [alertChannels, setAlertChannels] = useState<AlertChannelSummary | null>(null);
    const [alertOpenCount, setAlertOpenCount] = useState<OpenAlertsCount | null>(null);
    const lastGoodAlerts = useRef<{ data: HomeAlerts; fetchedAt: string } | null>(null);
    // ISO del dato cacheado que se está mostrando (null = dato fresco del fetch).
    const [alertsStaleAt, setAlertsStaleAt] = useState<string | null>(null);
    const [opportunities, setOpportunities] = useState<HomeOpportunity[]>([]);
    const [dcfScope, setDcfScope] = useState<DcfScope | null>(null);
    const [portfolioLoading, setPortfolioLoading] = useState(true);
    // ISO del dato cacheado que se está mostrando (null = dato fresco del fetch).
    const [portfolioStaleAt, setPortfolioStaleAt] = useState<string | null>(null);
    const [watchlistLoading, setWatchlistLoading] = useState(true);
    const [opportunitiesLoading, setOpportunitiesLoading] = useState(true);
    const [alertsLoading, setAlertsLoading] = useState(true);
    const [portfolioError, setPortfolioError] = useState<string | null>(null);
    const [watchlistError, setWatchlistError] = useState<string | null>(null);
    const [opportunitiesError, setOpportunitiesError] = useState<string | null>(null);
    const [alertsError, setAlertsError] = useState<string | null>(null);
    /** undefined = leyendo; null = N/D (fallo o presupuesto agotado); array = tesis guardadas. */
    const [thesisTickers, setThesisTickers] = useState<string[] | null | undefined>(undefined);
    const [visited, setVisited] = useState<VisitState>({ status: 'pending', tickers: [] });
    /** Puerta del sondeo de oportunidades (ver OPPORTUNITIES_GATE_CAP_MS):
     *  se abre una sola vez y no se cierra si una primaria reintenta. */
    const [opportunitiesGateOpen, setOpportunitiesGateOpen] = useState(false);

    const retrySection = (section: SectionKey) => {
        setRetrying((flags) => ({ ...flags, [section]: true }));
        setRetryTokens((tokens) => ({ ...tokens, [section]: tokens[section] + 1 }));
    };


    // Una sección, un disparador: cada «Reintentar» vuelve a pedir solo su
    // lectura (antes los cuatro reintentos relanzaban el loadData completo).
    // TODAS las secciones dependen también de userId: un cambio de cuenta sin
    // desmontar el componente relanza las tres lecturas y el flag `active`
    // descarta la respuesta tardía de la cuenta anterior.
    useEffect(() => {
        if (!enabled.portfolio) return;
        let active = true;
        const controller = new AbortController();

        const load = async () => {
            // Primera carga: pinta el último dato bueno guardado (con marca de
            // «Guardado de …») mientras llega el fetch. La clave va por
            // usuario: otra cuenta en este navegador no ve esta cartera.
            let cachedShown = false;
            {
                const cached = retryTokens.portfolio === 0 ? readCachedPortfolio(userId) : lastGoodPortfolio.current;
                if (cached) {
                    cachedShown = true;
                    lastGoodPortfolio.current = cached;
                    setPortfolioSummary(cached.summary);
                    setPortfolioStaleAt(cached.fetchedAt);
                    setPortfolioLoading(false);
                } else {
                    setPortfolioSummary(null);
                    setPortfolioStaleAt(null);
                    setPortfolioLoading(true);
                }
            }
            // En el reintento el aviso viejo se queda visible con su botón en
            // «Reintentando…»: si se borrara al empezar, pulsar Reintentar con
            // caché no produciría ningún cambio visible. El éxito lo borra
            // explícitamente en su rama; el fallo lo sustituye.
            if (retryTokens.portfolio === 0) setPortfolioError(null);
            const result = await readHomeSection<PortfolioSummary | null>('/api/home/portfolio', isPortfolioSection, null, controller.signal);
            if (!active) return;
            if (!result.error && result.data) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodPortfolio.current = { summary: result.data, fetchedAt: new Date().toISOString() };
                setPortfolioSummary(result.data);
                setPortfolioStaleAt(null);
                writeCachedPortfolio(userId, result.data);
                // El éxito borra el aviso viejo (en el reintento se queda
                // visible con su botón en «Reintentando…» hasta aquí).
                setPortfolioError(null);
            } else if (!cachedShown) {
                setPortfolioSummary(result.data);
                setPortfolioError(result.error);
            } else {
                // Con caché visible el aviso de error va sobre el dato guardado,
                // que sigue mostrándose con su marca de hora.
                setPortfolioError(result.error);
            }
            setPortfolioLoading(false);
            setRetrying((flags) => ({ ...flags, portfolio: false }));
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.portfolio, enabled.portfolio]);

    useEffect(() => {
        if (!enabled.alerts) return;
        let active = true;
        const controller = new AbortController();

        const load = async () => {
            // Primera carga: pinta las últimas alertas buenas guardadas (con
            // marca de «Guardado de …») mientras llega el fetch. Mismo patrón
            // que cartera y watchlist: si el motor cae, la sección sigue
            // enseñando ese dato con su fecha en vez de quedarse vacía.
            let cachedShown = false;
            {
                const cached = retryTokens.alerts === 0 ? readCachedAlerts(userId) : lastGoodAlerts.current;
                if (cached) {
                    cachedShown = true;
                    lastGoodAlerts.current = cached;
                    setAlerts(cached.data.rules);
                    setAlertsTotal(cached.data.total ?? cached.data.rules.length);
                    setTriggeredAlerts(cached.data.triggered);
                    setAlertChannels(cached.data.channels ?? null);
                    setAlertOpenCount(cached.data.openCount ?? null);
                    setAlertsStaleAt(cached.fetchedAt);
                    setAlertsLoading(false);
                } else {
                    setAlerts([]);
                    setAlertsTotal(0);
                    setTriggeredAlerts([]);
                    setAlertChannels(null);
                    setAlertOpenCount(null);
                    setAlertsStaleAt(null);
                    setAlertsLoading(true);
                }
            }
            // Como en cartera: en el reintento el aviso viejo se queda hasta que
            // la lectura se resuelve (el éxito lo borra con setAlertsError(null)
            // al final; el fallo lo sustituye).
            if (retryTokens.alerts === 0) setAlertsError(null);
            // Primera carga con reintento automático único ante fallo
            // transitorio: en frío la cola exacta puede agotar el
            // presupuesto calentando cachés y el reintento manual salía
            // bien; el usuario no debe ver error por eso. El reintento
            // manual sigue siendo una sola lectura.
            const result = await readHomeSection<HomeAlerts>('/api/home/alerts', isAlertsSection, { rules: [], total: 0, triggered: [], channels: null, openCount: null }, controller.signal, { retryTransientOnce: retryTokens.alerts === 0 });
            if (!active) return;
            if (!result.error) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodAlerts.current = { data: result.data, fetchedAt: new Date().toISOString() };
                setAlerts(result.data.rules);
                setAlertsTotal(result.data.total ?? result.data.rules.length);
                setTriggeredAlerts(result.data.triggered);
                setAlertChannels(result.data.channels ?? null);
                setAlertOpenCount(result.data.openCount ?? null);
                setAlertsStaleAt(null);
                writeCachedAlerts(userId, result.data);
                setAlertsError(null);
            } else if (!cachedShown) {
                setAlerts(result.data.rules);
                setAlertsTotal(result.data.total ?? result.data.rules.length);
                setTriggeredAlerts(result.data.triggered);
                setAlertChannels(result.data.channels ?? null);
                setAlertOpenCount(result.data.openCount ?? null);
                setAlertsError(result.error);
            } else {
                // Con caché visible el aviso de error va sobre el dato guardado,
                // que sigue mostrándose con su marca de hora.
                setAlertsError(result.error);
            }
            setAlertsLoading(false);
            setRetrying((flags) => ({ ...flags, alerts: false }));
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.alerts, enabled.alerts]);

    // Tesis guardadas para marcar el paso 3: una sola query DISTINCT del
    // backend, con presupuesto en el route handler. Si falla o no llega a
    // tiempo, el estado queda en null (N/D) y el paso NO se marca.
    useEffect(() => {
        if (!enabled.thesis) return;
        let active = true;
        const controller = new AbortController();
        const load = async () => {
            // Pendiente también en reintento: el paso vuelve a «leyendo» en
            // vez de quedarse en «Sin datos», y el botón de reintento de
            // «Primeros pasos» desaparece mientras la lectura está en vuelo
            // (sin doble clic accidental).
            setThesisTickers(undefined);
            const result = await readHomeSection<{ tickers: string[] | null }>('/api/home/thesis', isThesisSection, { tickers: null }, controller.signal);
            if (!active) return;
            setThesisTickers(result.error ? null : result.data.tickers);
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.thesis, enabled.thesis]);

    // El brief se verifica con las fichas abiertas en ESTE navegador
    // (visit-baseline guarda `cavaai:last-visit:<ticker>`). No hay lectura de
    // «visto» en el servidor: sin marcador local el paso queda sin marcar.
    /* eslint-disable react-hooks/set-state-in-effect -- lectura única de localStorage al montar; no hay fuente externa suscribible sin duplicar el estado. */
    useEffect(() => {
        try {
            setVisited({ status: 'ok', tickers: visitedTickers(window.localStorage) });
        } catch {
            setVisited({ status: 'unavailable', tickers: [] });
        }
    }, [userId]);
    /* eslint-enable react-hooks/set-state-in-effect */

    // Solo se cotizan las primeras WATCHLIST_PREVIEW_LIMIT entradas: el resto
    // son un contador y un enlace a /watchlist, no filas anónimas.
    useEffect(() => {
        if (!enabled.watchlist) return;
        let active = true;
        const controller = new AbortController();

        const load = async () => {
            // Primera carga: pinta la última vista previa buena guardada (con
            // marca de «Guardado de …») mientras llega el fetch. Si el servidor
            // cae, la sección sigue enseñando ese dato con su fecha en vez de
            // quedarse vacía: mismo patrón que la cartera, con clave por
            // usuario para que otra cuenta no vea esta watchlist.
            let cachedShown = false;
            {
                const cached = retryTokens.watchlist === 0 ? readCachedWatchlist(userId) : lastGoodWatchlist.current;
                if (cached) {
                    cachedShown = true;
                    lastGoodWatchlist.current = cached;
                    setWatchlistTotal(cached.preview.total);
                    setWatchlist(cached.preview.items);
                    setWatchlistStaleAt(cached.fetchedAt);
                    setWatchlistLoading(false);
                } else {
                    setWatchlistTotal(0);
                    setWatchlist([]);
                    setWatchlistStaleAt(null);
                    setWatchlistLoading(true);
                }
            }
            // Como en cartera: en el reintento el aviso viejo se queda visible
            // con su botón en «Reintentando…» hasta que la lectura se resuelve
            // (el éxito lo borra explícitamente en su rama; el fallo lo
            // sustituye).
            if (retryTokens.watchlist === 0) setWatchlistError(null);
            const result = await readHomeSection<HomeWatchlistPreview>(`/api/home/watchlist?limit=${WATCHLIST_PREVIEW_LIMIT}`, isWatchlistSection, { unavailable: false, total: 0, items: [] }, controller.signal);
            if (!active) return;
            if (result.error) {
                if (!cachedShown) {
                    setWatchlistTotal(0);
                    setWatchlist([]);
                }
                // Con caché visible el aviso de error va sobre el dato
                // guardado, que sigue mostrándose con su marca de hora.
                setWatchlistError(result.error);
                setWatchlistLoading(false);
                setRetrying((flags) => ({ ...flags, watchlist: false }));
                return;
            }
            setWatchlistTotal(result.data.total);
            const items = result.data.items;
            if (!active) return;
            // Solo el dato real y fresco sustituye al cacheado y se guarda;
            // un fallo nunca pisa el último dato bueno.
            lastGoodWatchlist.current = { preview: result.data, fetchedAt: new Date().toISOString() };
            writeCachedWatchlist(userId, result.data);
            setWatchlist(items);
            setWatchlistStaleAt(null);
            setWatchlistError(null);
            setWatchlistLoading(false);
            setRetrying((flags) => ({ ...flags, watchlist: false }));
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.watchlist, enabled.watchlist]);

    // La puerta se abre cuando cartera, alertas y watchlist han pintado
    // (loading en falso, también con dato guardado visible) o al tope si
    // alguna se atasca. Latch de un solo sentido: un reintento posterior de
    // una primaria no aborta ni repite el sondeo ya lanzado.
    /* eslint-disable react-hooks/set-state-in-effect -- latch de la puerta: el estado solo pasa a abierto una vez. */
    useEffect(() => {
        const primaryPainted = (!enabled.portfolio || !portfolioLoading)
            && (!enabled.alerts || !alertsLoading)
            && (!enabled.watchlist || !watchlistLoading);
        if (primaryPainted) setOpportunitiesGateOpen(true);
    }, [portfolioLoading, alertsLoading, watchlistLoading, enabled.portfolio, enabled.alerts, enabled.watchlist]);
    /* eslint-enable react-hooks/set-state-in-effect */
    useEffect(() => {
        const timer = setTimeout(() => setOpportunitiesGateOpen(true), OPPORTUNITIES_GATE_CAP_MS);
        return () => clearTimeout(timer);
    }, [userId]);

    useEffect(() => {
        if (!enabled.opportunities) return;
        // Primera carga tras la puerta; un reintento manual arranca ya.
        if (retryTokens.opportunities === 0 && !opportunitiesGateOpen) return;
        let active = true;
        const controller = new AbortController();

        const load = async () => {
            setOpportunitiesLoading(true);
            // Como en cartera: en el reintento el aviso viejo se queda hasta
            // que la lectura se resuelve (el éxito lo borra en su rama).
            if (retryTokens.opportunities === 0) setOpportunitiesError(null);
            // Siempre lectura propia, también en primera carga: nunca se
            // mezcla con las secciones rápidas del primer pintado.
            const probe = await settle(
                getHomeOpportunities({
                    marketCapMoreThan: MIN_MARKET_CAP,
                    limit: 10,
                    candidateLimit: DCF_CANDIDATE_LIMIT,
                }),
                [] as Awaited<ReturnType<typeof getHomeOpportunities>>,
            );
            if (!active) return;
            if (probe.error) {
                setOpportunities([]);
                setDcfScope(null);
                setOpportunitiesLoading(false);
                setRetrying((flags) => ({ ...flags, opportunities: false }));
                setOpportunitiesError(probe.error);
                return;
            }
            // F65: se prueban solo las primeras candidatas y se cuenta cuantas
            // se pudieron evaluar; un DCF fallido no equivale a "sin potencial".
            const results = probe.data;
            if (!active) return;
            // La lista completa se conserva en el estado para poder DECLARAR
            // cuántas fichas se recorta por el tope de la mirada.
            setOpportunities(results
                .map((result) => result.opportunity)
                .filter((op): op is HomeOpportunity => op !== null)
                .sort(compareOpportunities));
            setDcfScope(summarizeDcfProbe(results));
            setOpportunitiesError(null);
            setOpportunitiesLoading(false);
            setRetrying((flags) => ({ ...flags, opportunities: false }));
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.opportunities, enabled.opportunities, opportunitiesGateOpen]);

    return {
        portfolio: { summary: portfolioSummary, loading: portfolioLoading && enabled.portfolio, error: portfolioError, staleAt: portfolioStaleAt },
        alerts: { rules: alerts, total: alertsTotal, triggered: triggeredAlerts, channels: alertChannels, openCount: alertOpenCount, loading: alertsLoading && enabled.alerts, error: alertsError, staleAt: alertsStaleAt },
        watchlist: { items: watchlist, total: watchlistTotal, loading: watchlistLoading && enabled.watchlist, error: watchlistError, staleAt: watchlistStaleAt },
        opportunities: { items: opportunities, dcfScope, loading: opportunitiesLoading && enabled.opportunities, error: opportunitiesError },
        thesisTickers,
        visited,
        retrySection,
        retrying,
    };
}
