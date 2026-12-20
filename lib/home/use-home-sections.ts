'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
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
import { publishInboxCount } from '@/lib/alerts/inbox';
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
 *
 * Primera carga sincronizada: las lecturas primarias (cartera, alertas,
 * watchlist y tesis, las que alimentan el titular «Qué ha cambiado» y los
 * contadores) se piden en paralelo pero se PUBLICAN de una vez, cuando
 * todas han resuelto. Antes cada sección pintaba al llegar —y la caché
 * guardada antes que el dato fresco— así que el titular y los contadores
 * mezclaban fotos de instantes distintos, la «decisión de hoy» cambiaba
 * de fila según llegaban las lecturas y la página parpadeaba sección a
 * sección. Ahora hay un único estado de carga (firstLoadSettled=false,
 * un solo esqueleto en el componente) y una sola foto: cada sección
 * aporta su dato fresco o, si su lectura falló, su último dato bueno
 * guardado con su marca de hora y su error. La caché ya no se pinta
 * antes que el dato fresco: solo es el respaldo si la lectura falla.
 * Reintentos y secciones que se muestran después (Personalizar) publican
 * al instante, como antes: la sincronización es solo de la primera foto.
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
    alerts: { rules: HomeAlertRule[]; total: number; triggered: TriggeredAlertDelivery[]; channels: AlertChannelSummary | null; openCount: OpenAlertsCount | null; queueAsOf: string | null; queueStale: boolean; loading: boolean; error: string | null; staleAt: string | null };
    watchlist: { items: HomeWatchlistItem[]; total: number; loading: boolean; error: string | null; staleAt: string | null };
    opportunities: { items: HomeOpportunity[]; dcfScope: DcfScope | null; loading: boolean; error: string | null };
    /** undefined = leyendo; null = N/D (fallo o presupuesto agotado); array = tesis guardadas. */
    thesisTickers: string[] | null | undefined;
    /**
     * La primera foto primaria ya se publicó (todas las lecturas
     * primarias activas resolvieron, o venció el tope de sincronización):
     * hasta entonces el componente pinta un único esqueleto y ningún dato
     * parcial. Sin lecturas primarias activas es true desde el inicio.
     */
    firstLoadSettled: boolean;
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

/**
 * Tope de la foto sincronizada de primera carga: si una lectura primaria
 * se atasca (su presupuesto propio es de 8 s, y alertas reintenta una vez
 * ante fallo transitorio), Inicio no se queda en esqueleto esperándola.
 * Al vencer se publica lo ya resuelto y la sección atascada conserva su
 * esqueleto hasta que su lectura resuelva; el titular no se reescribe
 * con su llegada tardía porque sus filas exigen la sección resuelta.
 * Las lecturas primarias normales resuelven muy por debajo del tope.
 */
export const FIRST_SNAPSHOT_CAP_MS = 1_000;

/** Lecturas que forman la primera foto: alimentan titular y contadores. */
type PrimarySectionKey = 'portfolio' | 'alerts' | 'watchlist' | 'thesis';

/**
 * Coordinación mutable de la foto de primera carga: publicaciones
 * retenidas hasta que la foto esté completa y marca de ya publicada.
 * No es dato de render (nada de esto se pinta), así que vive en un
 * useRef: mutarlo no dispara renders y es lo que react-hooks/
 * immutability exige — antes era un useState mutado en sitio
 * (snapshot.revealed = true, pending.set/clear) y el gate lo marcaba
 * como error. Lo único de la foto que sí se pinta —qué lecturas
 * participan, para saber si la primera carga ya se publicó— va en
 * estado (snapshotMeta), porque el render no debe leer refs.
 */
interface FirstSnapshot {
    userId: string;
    participants: PrimarySectionKey[];
    pending: Map<PrimarySectionKey, () => void>;
    revealed: boolean;
}

function primaryParticipants(enabled: HomeSectionEnabled): PrimarySectionKey[] {
    return (['portfolio', 'alerts', 'watchlist', 'thesis'] as PrimarySectionKey[])
        .filter((key) => enabled[key]);
}

function createFirstSnapshot(userId: string, participants: PrimarySectionKey[]): FirstSnapshot {
    return { userId, participants, pending: new Map(), revealed: false };
}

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
    // Foto de la cola (fecha + degradada): viaja con triggered/openCount
    // para que Inicio declare de qué foto es cada cifra.
    const [alertQueueAsOf, setAlertQueueAsOf] = useState<string | null>(null);
    const [alertQueueStale, setAlertQueueStale] = useState(false);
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

    /**
     * Foto de primera carga (ver cabecera): participantes = lecturas
     * primarias activas al montar para esta cuenta. Cada una, al resolver,
     * deja su publicación en `pending`; cuando están todas (o vence el
     * tope) se ejecutan juntas en el mismo tick y React pinta una sola
     * foto. Cambiar de cuenta crea una foto nueva: la anterior no puede
     * publicar sobre la nueva (los efectos abortan y `active` descarta).
     *
     * Participantes y cuenta van en estado porque el render los lee
     * (firstLoadSettled); se congelan al montar y solo se recrean al
     * cambiar de cuenta, con las lecturas activas de ese momento —que
     * una sección se muestre u oculte después en Personalizar no altera
     * la foto, igual que antes—. La coordinación mutable (pending,
     * revealed) va en el ref, que solo se toca en efectos y callbacks.
     */
    const [snapshotMeta, setSnapshotMeta] = useState(() => ({
        userId,
        participants: primaryParticipants(enabled),
    }));
    if (snapshotMeta.userId !== userId) {
        setSnapshotMeta({ userId, participants: primaryParticipants(enabled) });
    }
    const snapshotRef = useRef<FirstSnapshot>(
        createFirstSnapshot(snapshotMeta.userId, snapshotMeta.participants),
    );
    // Al cambiar de cuenta, la foto del ref se recrea para la cuenta
    // nueva. Este efecto se declara antes que el tope y que las lecturas
    // primarias a propósito: los efectos corren en orden de declaración,
    // así que cuando una lectura arranca (inFirstSnapshot) o resuelve
    // (publishPrimary) el ref ya es el de su cuenta. En el montaje el
    // ref ya nace con la cuenta y los participantes correctos y esto
    // no hace nada; tampoco recrea la foto si solo cambia `enabled`.
    useEffect(() => {
        if (snapshotRef.current.userId !== snapshotMeta.userId) {
            snapshotRef.current = createFirstSnapshot(snapshotMeta.userId, snapshotMeta.participants);
        }
    }, [snapshotMeta]);
    const [snapshotSettledFor, setSnapshotSettledFor] = useState<string | null>(null);
    const firstLoadSettled = snapshotMeta.participants.length === 0
        || snapshotSettledFor === userId;

    const revealFirstSnapshot = useCallback(() => {
        const snapshot = snapshotRef.current;
        if (snapshot.revealed) return;
        snapshot.revealed = true;
        const publications = [...snapshot.pending.values()];
        snapshot.pending.clear();
        for (const publish of publications) publish();
        setSnapshotSettledFor(snapshot.userId);
    }, []);

    /**
     * Publica el resultado de una lectura primaria: retenido hasta que la
     * foto esté completa si es la primera carga de un participante;
     * inmediato en reintentos, tras el tope y para secciones que no
     * formaban la foto inicial (mostradas después en Personalizar).
     */
    const publishPrimary = useCallback((key: PrimarySectionKey, firstLoad: boolean, publish: () => void) => {
        const snapshot = snapshotRef.current;
        if (!firstLoad || snapshot.revealed || !snapshot.participants.includes(key)) {
            publish();
            return;
        }
        snapshot.pending.set(key, publish);
        if (snapshot.pending.size >= snapshot.participants.length) revealFirstSnapshot();
    }, [revealFirstSnapshot]);

    /** ¿Esta lectura forma parte de la foto aún sin publicar? */
    const inFirstSnapshot = useCallback((key: PrimarySectionKey, firstLoad: boolean) => {
        const snapshot = snapshotRef.current;
        return firstLoad && !snapshot.revealed && snapshot.participants.includes(key);
    }, []);

    // Tope de sincronización: una lectura atascada no deja Inicio en
    // esqueleto (ver FIRST_SNAPSHOT_CAP_MS). Se arma por cuenta/foto.
    useEffect(() => {
        if (snapshotMeta.participants.length === 0 || snapshotSettledFor === snapshotMeta.userId) return;
        const timer = setTimeout(revealFirstSnapshot, FIRST_SNAPSHOT_CAP_MS);
        return () => clearTimeout(timer);
    }, [snapshotMeta, snapshotSettledFor, revealFirstSnapshot]);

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
            // Primera carga en la foto sincronizada: el último dato bueno
            // guardado NO se pinta antes que el fresco (mezclaba fotos con
            // el resto de secciones); queda como respaldo si la lectura
            // falla, con su marca «Guardado de …». La clave va por usuario:
            // otra cuenta en este navegador no ve esta cartera. Fuera de la
            // foto (reintento o sección mostrada después) se pinta al
            // instante, como antes.
            const firstLoad = retryTokens.portfolio === 0;
            const gated = inFirstSnapshot('portfolio', firstLoad);
            let cachedShown = false;
            let cachedFallback: { summary: PortfolioSummary; fetchedAt: string } | null = null;
            {
                const cached = firstLoad ? readCachedPortfolio(userId) : lastGoodPortfolio.current;
                if (cached) {
                    lastGoodPortfolio.current = cached;
                    if (gated) {
                        cachedFallback = cached;
                        setPortfolioSummary(null);
                        setPortfolioStaleAt(null);
                        setPortfolioLoading(true);
                    } else {
                        cachedShown = true;
                        setPortfolioSummary(cached.summary);
                        setPortfolioStaleAt(cached.fetchedAt);
                        setPortfolioLoading(false);
                    }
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
            if (firstLoad) setPortfolioError(null);
            const result = await readHomeSection<PortfolioSummary | null>('/api/home/portfolio', isPortfolioSection, null, controller.signal);
            if (!active) return;
            if (!result.error && result.data) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodPortfolio.current = { summary: result.data, fetchedAt: new Date().toISOString() };
                writeCachedPortfolio(userId, result.data);
            }
            publishPrimary('portfolio', firstLoad, () => {
                if (!result.error && result.data) {
                    setPortfolioSummary(result.data);
                    setPortfolioStaleAt(null);
                    // El éxito borra el aviso viejo (en el reintento se queda
                    // visible con su botón en «Reintentando…» hasta aquí).
                    setPortfolioError(null);
                } else if (cachedFallback) {
                    // La lectura falló: la foto publica el último dato bueno
                    // guardado, fechado, con su error encima.
                    setPortfolioSummary(cachedFallback.summary);
                    setPortfolioStaleAt(cachedFallback.fetchedAt);
                    setPortfolioError(result.error);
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
            });
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.portfolio, enabled.portfolio, inFirstSnapshot, publishPrimary]);

    useEffect(() => {
        if (!enabled.alerts) return;
        let active = true;
        const controller = new AbortController();

        const load = async () => {
            // Como en cartera: en la foto sincronizada las últimas alertas
            // buenas guardadas no se pintan antes que el dato fresco (el
            // contador y el titular saldrían de otra foto); quedan como
            // respaldo fechado si la lectura falla. Fuera de la foto se
            // pintan al instante, como antes.
            const firstLoad = retryTokens.alerts === 0;
            const gated = inFirstSnapshot('alerts', firstLoad);
            let cachedShown = false;
            let cachedFallback: { data: HomeAlerts; fetchedAt: string } | null = null;
            const clearAlerts = () => {
                setAlerts([]);
                setAlertsTotal(0);
                setTriggeredAlerts([]);
                setAlertChannels(null);
                setAlertOpenCount(null);
                setAlertQueueAsOf(null);
                setAlertQueueStale(false);
                setAlertsStaleAt(null);
                setAlertsLoading(true);
            };
            const showAlerts = (data: HomeAlerts, staleAt: string | null) => {
                setAlerts(data.rules);
                setAlertsTotal(data.total ?? data.rules.length);
                setTriggeredAlerts(data.triggered);
                setAlertChannels(data.channels ?? null);
                setAlertOpenCount(data.openCount ?? null);
                setAlertQueueAsOf(data.queueAsOf ?? null);
                setAlertQueueStale(data.queueStale === true);
                setAlertsStaleAt(staleAt);
            };
            {
                const cached = firstLoad ? readCachedAlerts(userId) : lastGoodAlerts.current;
                if (cached) {
                    lastGoodAlerts.current = cached;
                    if (gated) {
                        cachedFallback = cached;
                        clearAlerts();
                    } else {
                        cachedShown = true;
                        showAlerts(cached.data, cached.fetchedAt);
                        setAlertsLoading(false);
                    }
                } else {
                    clearAlerts();
                }
            }
            // Como en cartera: en el reintento el aviso viejo se queda hasta que
            // la lectura se resuelve (el éxito lo borra con setAlertsError(null)
            // al final; el fallo lo sustituye).
            if (firstLoad) setAlertsError(null);
            // Primera carga con reintento automático único ante fallo
            // transitorio: en frío la cola exacta puede agotar el
            // presupuesto calentando cachés y el reintento manual salía
            // bien; el usuario no debe ver error por eso. El reintento
            // manual sigue siendo una sola lectura.
            const result = await readHomeSection<HomeAlerts>('/api/home/alerts', isAlertsSection, { rules: [], total: 0, triggered: [], channels: null, openCount: null }, controller.signal, { retryTransientOnce: firstLoad });
            if (!active) return;
            if (!result.error) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodAlerts.current = { data: result.data, fetchedAt: new Date().toISOString() };
                writeCachedAlerts(userId, result.data);
                // Reutiliza el openCount ya leído en /inicio para que la
                // campana de cabecera no dispare un GET /api/alerts/badge extra.
                if (result.data.openCount) publishInboxCount(result.data.openCount);
            }
            publishPrimary('alerts', firstLoad, () => {
                if (!result.error) {
                    showAlerts(result.data, null);
                    setAlertsError(null);
                } else if (cachedFallback) {
                    // La lectura falló: la foto publica el respaldo guardado,
                    // fechado, con su error encima.
                    showAlerts(cachedFallback.data, cachedFallback.fetchedAt);
                    setAlertsError(result.error);
                } else if (!cachedShown) {
                    showAlerts(result.data, null);
                    setAlertsError(result.error);
                } else {
                    // Con caché visible el aviso de error va sobre el dato guardado,
                    // que sigue mostrándose con su marca de hora.
                    setAlertsError(result.error);
                }
                setAlertsLoading(false);
                setRetrying((flags) => ({ ...flags, alerts: false }));
            });
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.alerts, enabled.alerts, inFirstSnapshot, publishPrimary]);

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
            // En la primera foto el contador de tesis de «Primeros pasos»
            // se publica con el resto, no antes ni después.
            publishPrimary('thesis', retryTokens.thesis === 0, () => {
                setThesisTickers(result.error ? null : result.data.tickers);
                setRetrying((flags) => ({ ...flags, thesis: false }));
            });
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.thesis, enabled.thesis, publishPrimary]);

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
            // Como en cartera: en la foto sincronizada la última vista
            // previa buena guardada no se pinta antes que el dato fresco
            // (su contador y su mayor movimiento saldrían de otra foto);
            // queda como respaldo fechado si la lectura falla, con clave
            // por usuario para que otra cuenta no vea esta watchlist.
            // Fuera de la foto se pinta al instante, como antes.
            const firstLoad = retryTokens.watchlist === 0;
            const gated = inFirstSnapshot('watchlist', firstLoad);
            let cachedShown = false;
            let cachedFallback: { preview: HomeWatchlistPreview; fetchedAt: string } | null = null;
            const clearWatchlist = () => {
                setWatchlistTotal(0);
                setWatchlist([]);
                setWatchlistStaleAt(null);
                setWatchlistLoading(true);
            };
            {
                const cached = firstLoad ? readCachedWatchlist(userId) : lastGoodWatchlist.current;
                if (cached) {
                    lastGoodWatchlist.current = cached;
                    if (gated) {
                        cachedFallback = cached;
                        clearWatchlist();
                    } else {
                        cachedShown = true;
                        setWatchlistTotal(cached.preview.total);
                        setWatchlist(cached.preview.items);
                        setWatchlistStaleAt(cached.fetchedAt);
                        setWatchlistLoading(false);
                    }
                } else {
                    clearWatchlist();
                }
            }
            // Como en cartera: en el reintento el aviso viejo se queda visible
            // con su botón en «Reintentando…» hasta que la lectura se resuelve
            // (el éxito lo borra explícitamente en su rama; el fallo lo
            // sustituye).
            if (firstLoad) setWatchlistError(null);
            const result = await readHomeSection<HomeWatchlistPreview>(`/api/home/watchlist?limit=${WATCHLIST_PREVIEW_LIMIT}`, isWatchlistSection, { unavailable: false, total: 0, items: [] }, controller.signal);
            if (!active) return;
            if (!result.error) {
                // Solo el dato real y fresco sustituye al cacheado y se guarda;
                // un fallo nunca pisa el último dato bueno.
                lastGoodWatchlist.current = { preview: result.data, fetchedAt: new Date().toISOString() };
                writeCachedWatchlist(userId, result.data);
            }
            publishPrimary('watchlist', firstLoad, () => {
                if (result.error) {
                    if (cachedFallback) {
                        // La lectura falló: la foto publica el respaldo
                        // guardado, fechado, con su error encima.
                        setWatchlistTotal(cachedFallback.preview.total);
                        setWatchlist(cachedFallback.preview.items);
                        setWatchlistStaleAt(cachedFallback.fetchedAt);
                    } else if (!cachedShown) {
                        setWatchlistTotal(0);
                        setWatchlist([]);
                    }
                    // Con caché visible el aviso de error va sobre el dato
                    // guardado, que sigue mostrándose con su marca de hora.
                    setWatchlistError(result.error);
                } else {
                    setWatchlistTotal(result.data.total);
                    setWatchlist(result.data.items);
                    setWatchlistStaleAt(null);
                    setWatchlistError(null);
                }
                setWatchlistLoading(false);
                setRetrying((flags) => ({ ...flags, watchlist: false }));
            });
        };

        void load();
        return () => {
            active = false;
            controller.abort();
        };
    }, [userId, retryTokens.watchlist, enabled.watchlist, inFirstSnapshot, publishPrimary]);

    // La puerta se abre cuando cartera, alertas y watchlist han pintado
    // (la foto sincronizada se publicó: loading en falso) o al tope si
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
        alerts: { rules: alerts, total: alertsTotal, triggered: triggeredAlerts, channels: alertChannels, openCount: alertOpenCount, queueAsOf: alertQueueAsOf, queueStale: alertQueueStale, loading: alertsLoading && enabled.alerts, error: alertsError, staleAt: alertsStaleAt },
        watchlist: { items: watchlist, total: watchlistTotal, loading: watchlistLoading && enabled.watchlist, error: watchlistError, staleAt: watchlistStaleAt },
        opportunities: { items: opportunities, dcfScope, loading: opportunitiesLoading && enabled.opportunities, error: opportunitiesError },
        thesisTickers,
        firstLoadSettled,
        visited,
        retrySection,
        retrying,
    };
}
