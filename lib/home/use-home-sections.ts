'use client';
import { useEffect, useRef, useState } from 'react';
import {
    DCF_CANDIDATE_LIMIT,
    summarizeDcfProbe,
    type DcfScope,
} from '@/lib/overview/dcf-candidates';
import { getPortfolioSummary, type PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { readCachedPortfolio, writeCachedPortfolio } from '@/lib/home/portfolio-cache';
import {
    getHomeWatchlistPreview,
    getHomeOpportunities,
    type HomeOpportunity,
    type HomeWatchlistItem,
    type HomeWatchlistPreview,
} from '@/lib/actions/home-overview.actions';
import { sectionErrorKey } from '@/lib/section-error';
import {
    getRecentTriggeredAlerts,
    getUserAlerts,
    type Alert,
    type TriggeredAlertDelivery,
} from '@/lib/actions/alerts.actions';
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
export type SectionKey = 'portfolio' | 'alerts' | 'watchlist' | 'opportunities';

const EMPTY_RETRY_TOKENS: Record<SectionKey, number> = {
    portfolio: 0,
    alerts: 0,
    watchlist: 0,
    opportunities: 0,
};

export type VisitState = { status: 'pending' | 'ok' | 'unavailable'; tickers: string[] };

/** Envuelve una lectura para que un fallo aislado no tumbe la sección: el
 *  resultado llega siempre con su mensaje de error al lado. */
function settle<T>(promise: Promise<T>, fallback: T): Promise<{ data: T; error: string | null }> {
    return promise
        .then((data) => ({ data, error: null as string | null }))
        .catch((error) => ({ data: fallback, error: sectionErrorKey(error) }));
}

type HomeSectionResponse<T> = { data: T; error: string | null };

// Primera carga: UNA petición por sección a sus route handlers
// (app/api/home/*). Las server actions de un cliente se ejecutan en serie
// y el POST agrupado anterior devolvía las tres secciones a la vez: la más
// rápida esperaba a la más lenta (cartera lista a los 64 ms, respuesta a
// los 344 ms por la watchlist; medido en prod, 11-nov-2026). Los fetch a
// route handlers corren EN PARALELO y cada sección pinta en cuanto llega.
// Oportunidades sigue aparte (sondeo DCF ~7 s, debajo del pliegue) y los
// «Reintentar» usan la lectura suelta (server action individual).
async function fetchHomeSection<T>(url: string, fallback: T): Promise<HomeSectionResponse<T>> {
    try {
        const response = await fetch(url, { headers: { Accept: 'application/json' } });
        if (!response.ok) return { data: fallback, error: sectionErrorKey(new Error(String(response.status))) };
        return (await response.json()) as HomeSectionResponse<T>;
    } catch (error) {
        return { data: fallback, error: sectionErrorKey(error) };
    }
}

export interface HomeSections {
    portfolio: { summary: PortfolioSummary | null; loading: boolean; error: string | null; staleAt: string | null };
    alerts: { rules: Alert[]; total: number; triggered: TriggeredAlertDelivery[]; loading: boolean; error: string | null };
    watchlist: { items: HomeWatchlistItem[]; total: number; loading: boolean; error: string | null };
    opportunities: { items: HomeOpportunity[]; dcfScope: DcfScope | null; loading: boolean; error: string | null };
    /** undefined = leyendo; null = N/D (fallo o presupuesto agotado); array = tesis guardadas. */
    thesisTickers: string[] | null | undefined;
    visited: VisitState;
    retrySection: (section: SectionKey) => void;
}

export function useHomeSections(userId: string): HomeSections {
    const [retryTokens, setRetryTokens] = useState<Record<SectionKey, number>>(EMPTY_RETRY_TOKENS);
    const [portfolioSummary, setPortfolioSummary] = useState<PortfolioSummary | null>(null);
    const lastGoodPortfolio = useRef<{ summary: PortfolioSummary; fetchedAt: string } | null>(null);
    const [watchlist, setWatchlist] = useState<HomeWatchlistItem[]>([]);
    const [watchlistTotal, setWatchlistTotal] = useState(0);
    const [alerts, setAlerts] = useState<Alert[]>([]);
    // Total de reglas activas: el endpoint del inicio solo manda las 3 que se pintan.
    const [alertsTotal, setAlertsTotal] = useState(0);
    const [triggeredAlerts, setTriggeredAlerts] = useState<TriggeredAlertDelivery[]>([]);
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

    const retrySection = (section: SectionKey) =>
        setRetryTokens((tokens) => ({ ...tokens, [section]: tokens[section] + 1 }));


    // Una sección, un disparador: cada «Reintentar» vuelve a pedir solo su
    // lectura (antes los cuatro reintentos relanzaban el loadData completo).
    // TODAS las secciones dependen también de userId: un cambio de cuenta sin
    // desmontar el componente relanza las tres lecturas y el flag `active`
    // descarta la respuesta tardía de la cuenta anterior.
    useEffect(() => {
        let active = true;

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
            setPortfolioError(null);
            const result = retryTokens.portfolio === 0
                ? await fetchHomeSection('/api/home/portfolio', null as PortfolioSummary | null)
                : await settle(getPortfolioSummary(userId), null as PortfolioSummary | null);
            if (!active) return;
            if (!result.error && result.data) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodPortfolio.current = { summary: result.data, fetchedAt: new Date().toISOString() };
                setPortfolioSummary(result.data);
                setPortfolioStaleAt(null);
                writeCachedPortfolio(userId, result.data);
            } else if (!cachedShown) {
                setPortfolioSummary(result.data);
                setPortfolioError(result.error);
            } else {
                // Con caché visible el aviso de error va sobre el dato guardado,
                // que sigue mostrándose con su marca de hora.
                setPortfolioError(result.error);
            }
            setPortfolioLoading(false);
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId, retryTokens.portfolio]);

    useEffect(() => {
        let active = true;

        const load = async () => {
            setAlertsLoading(true);
            setAlertsError(null);
            const result = retryTokens.alerts === 0
                ? await fetchHomeSection('/api/home/alerts', { rules: [] as Alert[], total: 0, triggered: [] as TriggeredAlertDelivery[] })
                : await settle(
                    Promise.all([getUserAlerts(), getRecentTriggeredAlerts(3)]).then(([rules, triggered]) => ({ rules, total: rules.length, triggered })),
                    { rules: [] as Alert[], total: 0, triggered: [] as TriggeredAlertDelivery[] },
                );
            if (!active) return;
            setAlerts(result.data.rules);
            setAlertsTotal(result.data.total ?? result.data.rules.length);
            setTriggeredAlerts(result.data.triggered);
            setAlertsLoading(false);
            setAlertsError(result.error);
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId, retryTokens.alerts]);

    // Tesis guardadas para marcar el paso 3: una sola query DISTINCT del
    // backend, con presupuesto en el route handler. Si falla o no llega a
    // tiempo, el estado queda en null (N/D) y el paso NO se marca.
    useEffect(() => {
        let active = true;
        const load = async () => {
            const result = await fetchHomeSection<{ tickers: string[] | null }>('/api/home/thesis', { tickers: null });
            if (!active) return;
            const tickers = !result.error && result.data ? result.data.tickers : null;
            setThesisTickers(Array.isArray(tickers) ? tickers : null);
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId]);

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
        let active = true;

        const load = async () => {
            setWatchlistLoading(true);
            setWatchlistError(null);
            const result = retryTokens.watchlist === 0
                ? await fetchHomeSection(`/api/home/watchlist?limit=${WATCHLIST_PREVIEW_LIMIT}`, { unavailable: false, total: 0, items: [] as HomeWatchlistItem[] } as HomeWatchlistPreview)
                : await settle(
                    getHomeWatchlistPreview(WATCHLIST_PREVIEW_LIMIT).then((preview) => {
                        if (preview.unavailable) throw new Error('watchlist unavailable');
                        return preview;
                    }),
                    { unavailable: false, total: 0, items: [] as HomeWatchlistItem[] },
                );
            if (!active) return;
            if (result.error) {
                setWatchlistTotal(0);
                setWatchlist([]);
                setWatchlistLoading(false);
                setWatchlistError(result.error);
                return;
            }
            setWatchlistTotal(result.data.total);
            const items = result.data.items;
            if (!active) return;
            setWatchlist(items);
            setWatchlistLoading(false);
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId, retryTokens.watchlist]);

    useEffect(() => {
        let active = true;

        const load = async () => {
            setOpportunitiesLoading(true);
            setOpportunitiesError(null);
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
                .sort((a, b) => b.upside - a.upside));
            setDcfScope(summarizeDcfProbe(results));
            setOpportunitiesLoading(false);
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId, retryTokens.opportunities]);

    return {
        portfolio: { summary: portfolioSummary, loading: portfolioLoading, error: portfolioError, staleAt: portfolioStaleAt },
        alerts: { rules: alerts, total: alertsTotal, triggered: triggeredAlerts, loading: alertsLoading, error: alertsError },
        watchlist: { items: watchlist, total: watchlistTotal, loading: watchlistLoading, error: watchlistError },
        opportunities: { items: opportunities, dcfScope, loading: opportunitiesLoading, error: opportunitiesError },
        thesisTickers,
        visited,
        retrySection,
    };
}
