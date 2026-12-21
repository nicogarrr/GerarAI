'use client';

import dynamic from 'next/dynamic';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useTransition } from 'react';

import { Button } from '@/components/ui/button';
import { Pagination } from '@/components/ui/pagination';
import { paginateItems } from '@/lib/ux/pagination';
import { Panel } from '@/components/ui/panel';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { AccountSummary } from './AccountSummary';
import { OrderTicket } from './OrderTicket';
import { formatCountEs } from '@/lib/format';
import { useT, useLocale, useFormat } from '@/lib/i18n/client';
import { paperTradingMessage } from '@/lib/paper-trading/messages-en';
import { valuationMatches, type DemoValuation } from '@/lib/market/demo-valuation';
import type { DemoStateView, HistoryPageResult, HistoryRow, SubmitFill, SubmitFx, SubmitSplit, TicketConfirmation } from './submit';
import type { DemoOptionChainResult } from '@/lib/paper-trading/option-chain-view';

// Pestañas que no son la inicial (Operar): su contenido solo se monta al
// activarlas (Radix desmonta las inactivas), así que viaja en chunks
// diferidos en vez de en el bundle inicial de /paper-trading.
// Loaders con nombre: el mismo import() alimenta next/dynamic y la precarga
// en hover/focus de la pestaña, así el primer clic nunca ve un panel vacío.
const loadFxTicket = () => import('./FxTicket').then((m) => m.FxTicket);
const loadSplitTicket = () => import('./SplitTicket').then((m) => m.SplitTicket);
const loadPositionsTable = () => import('./PositionsTable').then((m) => m.PositionsTable);
const loadLedgerTable = () => import('./LedgerTable').then((m) => m.LedgerTable);
const FxTicket = dynamic(loadFxTicket, { loading: () => null });
const SplitTicket = dynamic(loadSplitTicket, { loading: () => null });
const PositionsTable = dynamic(loadPositionsTable, { loading: () => null });
const LedgerTable = dynamic(loadLedgerTable, { loading: () => null });
// La pestaña Divisas monta dos chunks (ticket FX y ticket de split).
const preloadDivisas = () => { void loadFxTicket(); void loadSplitTicket(); };
const preloadPosiciones = () => { void loadPositionsTable(); };
const preloadHistorial = () => { void loadLedgerTable(); };

export type ManualDemoPanelProps = {
    /** Vista de la cuenta devuelta por la acción; null mientras no está conectada. */
    account: DemoStateView | null;
    /** Historial de órdenes (ejecutadas y rechazadas, append-only): PRIMERA página. */
    ledger: HistoryRow[];
    /** Si la primera lectura falló, [] no demuestra que el libro esté vacío. */
    loadError?: string | null;
    /** ¿Hay más historial tras la primera página y con qué cursor pedirlo? */
    historyHasMore?: boolean;
    historyNextBefore?: string | null;
    /** Pide la página siguiente del historial (cursor estable, sin offset). */
    loadMoreHistory?: (before: string) => Promise<HistoryPageResult>;
    submitFill: SubmitFill;
    submitFx: SubmitFx;
    /** Registro de splits; sin él la sección no se muestra. */
    submitSplit?: SubmitSplit;
    /** Cadena de opciones real diferida (CBOE) para el selector guiado del ticket. */
    fetchOptionChain?: ((underlying: string) => Promise<DemoOptionChainResult>) | null;
    /** Valoración inicial con cotizaciones reales (null = no disponible). */
    valuation?: DemoValuation | null;
    /** Epoch ms en que se consultaron las cotizaciones de `valuation`. */
    valuationAsOf?: number | null;
    /** Vuelve a consultar cotizaciones bajo demanda. El panel lo llama solo:
     *  según el horizonte, con pestaña visible y posiciones abiertas, o con el
     *  botón manual. */
    refreshValuation?: () => Promise<RefreshResult>;
    /** Cadencia de auto-refresco según horizonte (suelo 60 s). */
    refreshSeconds?: number;
};

export type RefreshResult =
    | { ok: true; valuation: DemoValuation; asOf: number; listingUnavailable: boolean; quoteFetchFailed: boolean; retryAfterSeconds: number | null }
    | { ok: false; error: string };

const ASOF_OPTIONS: Intl.DateTimeFormatOptions = { timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };

/** Cadencia base del auto-refresco: 60 s, el patrón de sondeo ya usado por
 *  la app (LiveMarketsPanel). OJO: Mercados usa Yahoo y esta valoración usa
 *  Finnhub; la cuota del plan Finnhub NO está verificada, así que el diseño
 *  no depende de ella: solo cuenta con pestaña visible, 1 llamada por
 *  símbolo distinto por ciclo (tope 25, acción existente) y backoff
 *  exponencial ante fallos (también cubre reintentos del listado US, que un
 *  fallo no cachea). */
const VALUATION_REFRESH_MS = 60_000;
const MAX_REFRESH_BACKOFF_MS = 16 * 60_000;

function ValuationSummary({ valuation, asOf, onRefresh, refreshIntervalMs, pending, error }: {
    valuation: DemoValuation;
    asOf: number | null;
    onRefresh: (() => void) | null;
    refreshIntervalMs: number | null;
    pending: boolean;
    error: string | null;
}) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    const asofFormat = new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', ASOF_OPTIONS);
    const countText = locale === 'en'
        ? (valuation.coverage.total === 1 ? '1 position' : `${valuation.coverage.total} positions`)
        : formatCountEs(valuation.coverage.total, 'posición', 'posiciones', locale);
    return (
        <div className="mb-3 space-y-2 rounded-lg border border-gray-800 bg-gray-900/40 p-3 text-sm text-gray-300">
            <p>
                {ti('paperTrading.valuation.valuedCoverage', { valued: String(valuation.coverage.valued), count: countText })}
                {valuation.totals.length > 0 ? ti('paperTrading.valuation.withTotals') : ti('paperTrading.valuation.noTotals')}
            </p>
            {valuation.totals.length > 0 ? (
                <ul className="space-y-0.5">
                    {valuation.totals.map((total) => (
                        <li key={total.currency}>
                            {ti('paperTrading.valuation.totalLine', { currency: total.currency, marketValue: f.formatMoney(total.marketValue, total.currency), unrealized: f.formatMoney(total.unrealizedPnl, total.currency) })}
                        </li>
                    ))}
                </ul>
            ) : null}
            <p className="text-xs text-gray-500">
                {ti('paperTrading.valuation.note')}
                {refreshIntervalMs !== null ? (
                    <>. {ti('paperTrading.valuation.refreshHint', { minutes: f.formatNumber(refreshIntervalMs / 60_000) })}</>
                ) : null}
                {asOf ? ti('paperTrading.valuation.asOf', { time: asofFormat.format(new Date(asOf)) }) : ''}.
            </p>
            {error ? <p role="alert" className="text-xs text-gray-400">{error}</p> : null}
            {onRefresh ? (
                <Button type="button" variant="outline" size="sm" onClick={onRefresh} disabled={pending}>
                    {pending ? ti('paperTrading.valuation.refreshing') : ti('paperTrading.valuation.refresh')}
                </Button>
            ) : null}
        </div>
    );
}

/**
 * Panel de la cuenta demo MANUAL (paper trading). Todo es presentacional por
 * props: quien renderiza decide de dónde salen el estado y las acciones.
 *
 * Es una demo de práctica con dinero ficticio: las operaciones se registran
 * con el precio que introduce el usuario (manual simulada). No hay motor de
 * órdenes límite ni conexión con un broker; el registro sigue siendo manual.
 * Lo único automático es la reconsulta de la valoración mostrada (según el horizonte
 * con la pestaña visible), nunca el precio de los fills.
 */
export function ManualDemoPanel({ account, ledger, loadError = null, submitFill, submitFx, submitSplit, fetchOptionChain = null, valuation: initialValuation = null, valuationAsOf = null, refreshValuation, historyHasMore = false, historyNextBefore = null, loadMoreHistory, refreshSeconds = 60 }: ManualDemoPanelProps) {
    const ti = useT();
    const locale = useLocale();
    const wired = account !== null;
    const router = useRouter();
    const tabParam = useSearchParams().get('tab');
    const view = tabParam === 'divisas' || tabParam === 'posiciones' || tabParam === 'historial' ? tabParam : 'operar';
    // El historial nativo actualiza la URL al instante; Next sincroniza
    // useSearchParams en una transición. Mantener el foco y el panel juntos
    // mientras tanto, como en Cartera, sin tocar el borrador de una orden.
    const [activeTab, setActiveTab] = useState<string>(view);
    const [previousTab, setPreviousTab] = useState(tabParam);
    if (previousTab !== tabParam) {
        setPreviousTab(tabParam);
        setActiveTab(view);
    }
    const changeTab = (next: string) => {
        setActiveTab(next);
        const url = new URL(window.location.href);
        if (next === 'operar') url.searchParams.delete('tab');
        else url.searchParams.set('tab', next);
        window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    };

    // Radix desmonta las pestañas inactivas. Conservar borrador e id al
    // consultar Historial, solo mientras pueda faltar la confirmación.
    const [trade, setTrade] = useState<TicketConfirmation>('confirmed');
    const [fx, setFx] = useState<TicketConfirmation>('confirmed');
    const [split, setSplit] = useState<TicketConfirmation>('confirmed');
    const unknownSubmission = [trade, fx, split].includes('unknown');
    const [checkingHistory, startCheckHistory] = useTransition();
    const historyAvailable = wired && loadError === null;
    const retryRead = () => startCheckHistory(() => router.refresh());
    const detail = loadError ? paperTradingMessage(loadError, locale) : ti('common.states.errorHint');
    const readFailure = historyAvailable ? null : (
        <div className="space-y-2 rounded-lg border border-gray-700/60 bg-gray-800/40 px-3 py-2 text-sm text-gray-300">
            <p role="alert">
                {wired ? `${ti('paperTrading.panel.historyLabel')}: ${detail}` : ti('paperTrading.page.loadError', { error: detail })}
            </p>
            <Button type="button" className="min-h-11" variant="outline" disabled={checkingHistory} onClick={retryRead}>
                {checkingHistory ? ti('common.states.loading') : wired ? ti('paperTrading.panel.refreshHistory') : ti('common.actions.retry')}
            </Button>
        </div>
    );
    const [valuation, setValuation] = useState(initialValuation);
    const [asOf, setAsOf] = useState(valuationAsOf);
    const [refreshError, setRefreshError] = useState<string | null>(null);
    const [previousValuation, setPreviousValuation] = useState({ value: initialValuation, asOf: valuationAsOf });
    const valuationGeneration = useRef(0);
    useLayoutEffect(() => {
        valuationGeneration.current += 1;
    }, [initialValuation, valuationAsOf]);
    // Un refresh de la página puede renovar la valoración sin remontar el panel.
    // El asOf es la fecha de la cotización más antigua, no el orden de las lecturas.
    if (previousValuation.value !== initialValuation || previousValuation.asOf !== valuationAsOf) {
        setPreviousValuation({ value: initialValuation, asOf: valuationAsOf });
        setValuation(initialValuation);
        setAsOf(valuationAsOf);
        setRefreshError(null);
    }
    const [pending, startTransition] = useTransition();
    // Paginación del historial: `ledger` (prop) es la primera página; las
    // siguientes se acumulan aquí. Transición PROPIA (no comparte `pending`
    // con el refresco de cotizaciones): son consultas independientes.
    const [extraRows, setExtraRows] = useState<HistoryRow[]>([]);
    const [historyCursor, setHistoryCursor] = useState<string | null>(historyNextBefore);
    const [moreHistory, setMoreHistory] = useState(historyHasMore);
    const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
    const [loadingMore, startLoadMore] = useTransition();
    // Página visible del historial (paginación, sin scroll infinito).
    const [historyPage, setHistoryPage] = useState(1);
    // Un refresh del servidor (fill, rechazo, F5) trae una PRIMERA página
    // nueva en `ledger`: se descartan las extra acumuladas (siguen pudiendo
    // cargarse con el botón) para no mezclar filas de la foto anterior.
    // Ajuste DURANTE el render (patrón oficial de React para resetear estado
    // cuando cambia una prop), no un efecto: así nunca se pinta la mezcla.
    // Una petición de «Siguiente» puede terminar después de este reset.
    // Invalidar también sus errores y su cursor, incluso al volver de A a B a A.
    const historyGeneration = useRef(0);
    useLayoutEffect(() => {
        historyGeneration.current += 1;
    }, [ledger]);
    const [prevLedger, setPrevLedger] = useState(ledger);
    if (prevLedger !== ledger) {
        setPrevLedger(ledger);
        setExtraRows([]);
        setHistoryCursor(historyNextBefore);
        setMoreHistory(historyHasMore);
        setLoadMoreError(null);
        setHistoryPage(1);
    }
    const loadedHistory = [...ledger, ...extraRows];
    const historyView = paginateItems(loadedHistory, historyPage);
    // Paginación por cursor: «Siguiente» en la última página cargada pide el
    // siguiente bloque al servidor y, si llega, avanza a esa página.
    const onHistoryPageChange = (target: number) => {
        if (target <= historyView.pages) {
            setHistoryPage(target);
            return;
        }
        onLoadMoreHistory(() => setHistoryPage(target));
    };
    const onLoadMoreHistory = (onLoaded?: () => void) => {
        if (!loadMoreHistory || !historyCursor) return;
        const before = historyCursor;
        const generation = historyGeneration.current;
        startLoadMore(async () => {
            setLoadMoreError(null);
            let result: HistoryPageResult;
            try {
                result = await loadMoreHistory(before);
            } catch {
                if (generation === historyGeneration.current) setLoadMoreError(ti('paperTrading.panel.loadMoreNetwork'));
                return;
            }
            if (generation !== historyGeneration.current) return;
            if (!result.ok) {
                setLoadMoreError(paperTradingMessage(result.message, locale));
                return;
            }
            // Una misma orden puede estar en dos bloques del mismo historial.
            setExtraRows((prev) => {
                const seen = new Set([...ledger, ...prev].map((r) => r.clientOrderId));
                return [...prev, ...result.orders.filter((r) => !seen.has(r.clientOrderId))];
            });
            setMoreHistory(result.hasMore);
            setHistoryCursor(result.nextBefore);
            if (result.orders.length > 0) onLoaded?.();
        });
    };
    // No mezclar totales anteriores con posiciones nuevas.
    const positions = account?.positions ?? [];
    const valuationIsCurrent = valuation !== null && valuationMatches(valuation, positions);
    const activeValuation = valuationIsCurrent ? valuation : null;
    // Candado COMPARTIDO entre el botón manual y el auto-refresco (ref:
    // solo se toca en handlers/efectos, no en render). Como nunca hay más de
    // una consulta en vuelo, ninguna respuesta vieja puede pisar el resultado
    // de una más nueva. `refreshing` es el busy real (manual u automático):
    // los botones se deshabilitan y muestran «Consultando…» mientras tanto,
    // así un clic durante una consulta no muere sin aviso.
    const refreshLock = useRef({ inFlight: false, failures: 0, lastStart: 0, holdUntil: 0 });
    const [refreshing, setRefreshing] = useState(false);
    const runRefresh = useCallback(async () => {
        if (!refreshValuation) return;
        const lock = refreshLock.current;
        if (lock.inFlight) return;
        const generation = valuationGeneration.current;
        lock.inFlight = true;
        lock.lastStart = Date.now();
        setRefreshing(true);
        try {
            const result = await refreshValuation();
            if (result.ok) {
                // Fallos transitorios con respuesta ok (filas N/D): listado
                // de divisas caído o TODAS las cotizaciones fallidas (429,
                // red, timeout). Cuestan fetch y no valoran nada: arman el
                // backoff. Un dato genuinamente ausente o viejo NO lo arma.
                lock.failures = result.listingUnavailable || result.quoteFetchFailed ? lock.failures + 1 : 0;
                // Retry-After expuesto por el proveedor: no reintentar antes.
                lock.holdUntil = result.retryAfterSeconds ? Date.now() + result.retryAfterSeconds * 1000 : 0;
                if (generation === valuationGeneration.current) {
                    setValuation(result.valuation);
                    setAsOf(result.asOf);
                    setRefreshError(null);
                }
            } else {
                lock.failures += 1;
                if (generation === valuationGeneration.current) setRefreshError(ti('paperTrading.valuation.refreshError', { error: result.error }));
            }
        } catch {
            lock.failures += 1;
            if (generation === valuationGeneration.current) setRefreshError(ti('paperTrading.valuation.refreshErrorNetwork'));
        } finally {
            lock.inFlight = false;
            setRefreshing(false);
        }
    }, [refreshValuation, ti]);
    const onRefresh = () => {
        if (refreshValuation) startTransition(() => runRefresh());
    };
    const refreshBusy = pending || refreshing;

    // Auto-refresco de la valoración: una cotización servida envejece sola,
    // así que el panel la reconsulta periódicamente sin acción del usuario.
    // Puertas: pestaña visible, posiciones abiertas, candado compartido y
    // backoff exponencial tras fallos (intervalo×2^n, tope 16 min).
    // Al volver a la pestaña se repone si el último intento ya cumplió su
    // espera. Sin endpoint nuevo: reutiliza la acción de valoración.
    // La cadencia es APROXIMADA: el intervalo marca los ticks y due() mide
    // desde el inicio de la última consulta, así que el ritmo real es
    // de 1-2 intervalos según la fase y duración de la consulta, o más con
    // backoff o Retry-After. El copy lo dice («aproximadamente»): nada de prometer
    // una monitorización exacta.
    const hasPositions = positions.length > 0;
    const refreshIntervalMs = Math.max(VALUATION_REFRESH_MS, refreshSeconds * 1000);
    useEffect(() => {
        if (!refreshValuation || !hasPositions) return;
        const due = () => {
            const lock = refreshLock.current;
            const wait = Math.min(refreshIntervalMs * 2 ** lock.failures, MAX_REFRESH_BACKOFF_MS);
            return Date.now() - lock.lastStart >= wait && Date.now() >= lock.holdUntil;
        };
        const tick = () => {
            if (document.visibilityState !== 'visible' || !due()) return;
            void runRefresh();
        };
        const timer = window.setInterval(tick, refreshIntervalMs);
        const onVisible = () => {
            if (document.visibilityState === 'visible' && due()) tick();
        };
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            window.clearInterval(timer);
            document.removeEventListener('visibilitychange', onVisible);
        };
    }, [refreshValuation, hasPositions, runRefresh, refreshIntervalMs]);
    return (
        <div className="mt-6 space-y-6">
            <p className="rounded-lg border border-gray-800 bg-gray-900/40 p-3 text-sm text-gray-400">
                {ti('paperTrading.panel.intro')}
            </p>

            {account ? <AccountSummary account={account} /> : null}

            <Tabs value={activeTab} onValueChange={changeTab}>
                <TabsList aria-label={ti('paperTrading.page.title')} className="min-h-[50px]">
                    <TabsTrigger className="min-h-11" value="operar">{ti('paperTrading.panel.tabTrade')}</TabsTrigger>
                    <TabsTrigger className="min-h-11" value="divisas" onPointerEnter={preloadDivisas} onFocus={preloadDivisas}>{ti('paperTrading.panel.tabFx')}</TabsTrigger>
                    <TabsTrigger className="min-h-11" value="posiciones" onPointerEnter={preloadPosiciones} onFocus={preloadPosiciones}>{ti('paperTrading.panel.tabPositions')}</TabsTrigger>
                    <TabsTrigger className="min-h-11" value="historial" onPointerEnter={preloadHistorial} onFocus={preloadHistorial}>{ti('paperTrading.panel.tabHistory')}</TabsTrigger>
                </TabsList>
                {activeTab !== 'historial' && (wired || activeTab !== 'posiciones') ? readFailure : null}
                <TabsContent
                    value="operar"
                    className="mt-4"
                    forceMount={trade !== 'confirmed' || undefined}
                    hidden={activeTab !== 'operar'}
                    inert={activeTab !== 'operar'}
                >
                    <Panel title={ti('paperTrading.panel.tradePanel')}>
                        {/* account real del servidor: el ticket guía con saldo
                            y posición en la divisa elegida (sin inventar). */}
                        <OrderTicket submitFill={submitFill} onConfirmation={setTrade} disabled={!wired} account={account} fetchOptionChain={fetchOptionChain} />
                    </Panel>
                </TabsContent>
                <TabsContent
                    value="divisas"
                    className="mt-4"
                    forceMount={fx !== 'confirmed' || split !== 'confirmed' || undefined}
                    hidden={activeTab !== 'divisas'}
                    inert={activeTab !== 'divisas'}
                >
                    <Panel title={ti('paperTrading.panel.fxPanel')}>
                        <FxTicket submitFx={submitFx} onConfirmation={setFx} disabled={!wired} account={account} />
                    </Panel>
                    {submitSplit ? (
                        <div className="mt-4">
                            <Panel title={ti('paperTrading.panel.splitPanel')}>
                                <SplitTicket submitSplit={submitSplit} onConfirmation={setSplit} disabled={!wired} account={account} />
                            </Panel>
                        </div>
                    ) : null}
                </TabsContent>
                <TabsContent value="posiciones" className="mt-4">
                    <Panel title={ti('paperTrading.panel.positionsPanel')}>
                        {!wired ? readFailure : activeValuation ? (
                            <ValuationSummary
                                valuation={activeValuation}
                                asOf={asOf}
                                onRefresh={refreshValuation ? onRefresh : null}
                                refreshIntervalMs={refreshValuation && hasPositions ? refreshIntervalMs : null}
                                pending={refreshBusy}
                                error={refreshError}
                            />
                        ) : refreshValuation && positions.length > 0 ? (
                            <div className="mb-3 space-y-2">
                                <p className="text-xs text-gray-500">
                                    {valuation
                                        ? ti('paperTrading.valuation.stale')
                                        : ti('paperTrading.valuation.unavailable')}
                                </p>
                                {refreshError ? <p role="alert" className="text-xs text-gray-400">{refreshError}</p> : null}
                                <Button type="button" variant="outline" size="sm" onClick={onRefresh} disabled={refreshBusy}>
                                    {refreshBusy ? ti('paperTrading.valuation.refreshing') : ti('paperTrading.valuation.consult')}
                                </Button>
                            </div>
                        ) : null}
                        {wired ? <PositionsTable positions={positions} valuation={activeValuation} /> : null}
                    </Panel>
                </TabsContent>
                <TabsContent value="historial" className="mt-4">
                    <Panel title={ti('paperTrading.panel.historyPanel')}>
                        {unknownSubmission ? (
                            <div className="mb-3 space-y-2">
                                <p role="status" className="text-sm text-gray-400">{ti('paperTrading.panel.historyMayBeStale')}</p>
                                {historyAvailable ? (
                                    <Button type="button" variant="outline" disabled={checkingHistory || loadingMore} onClick={retryRead}>
                                        {ti('paperTrading.panel.refreshHistory')}
                                    </Button>
                                ) : null}
                            </div>
                        ) : null}
                        {historyAvailable ? (
                            <>
                                <LedgerTable entries={historyView.items} />
                                <Pagination
                                    busy={loadingMore || checkingHistory}
                                    className="mt-3"
                                    hasMore={Boolean(loadMoreHistory && moreHistory)}
                                    label={ti('paperTrading.panel.historyLabel')}
                                    onPageChange={onHistoryPageChange}
                                    page={historyView.page}
                                    pages={historyView.pages}
                                />
                                {loadMoreError ? (
                                    <p role="alert" className="mt-2 text-xs text-gray-400">
                                        {ti('paperTrading.panel.loadMoreError', { error: loadMoreError })}
                                    </p>
                                ) : null}
                            </>
                        ) : readFailure}
                    </Panel>
                </TabsContent>
            </Tabs>
        </div>
    );
}
