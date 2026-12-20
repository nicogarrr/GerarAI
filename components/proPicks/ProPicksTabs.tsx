'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import { useRouter } from 'next/navigation';
import { BarChart3, Loader2, Play } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useLocale, useT } from '@/lib/i18n/client';
import type { ProPicksTab } from '@/lib/propicks/tabs';
import { createTranslator } from '@/lib/i18n/translate';
import EnhancedProPicksContent from './EnhancedProPicksContent';
import type { DcaRequestState } from './DcaBacktestPanel';
import { STRATEGY_CATALOG, mergeStrategies } from './monthlyRebalance';
import { localizeStrategy } from './strategy-display';
import { runWalkForwardBacktest, type WalkForwardBacktestResult } from '@/lib/actions/propicks-backtest.actions';
import { generateProPicksForStrategy, type ProPick } from '@/lib/actions/proPicks.actions';

// Las vistas de cada pestaña ya se montaban solo al abrirla (los TabsContent
// de Radix no renderizan el panel inactivo), pero con imports estáticos su JS
// viajaba igual en el bundle inicial de /propicks (~28 KB gz). Con dynamic
// cada vista se descarga la primera vez que se abre su pestaña. «Selección IA»
// se queda eager: es la pestaña inicial (LCP) y va montada siempre (forceMount)
// para no perder la selección al cambiar de pestaña.
const TabFallback = () => {
    const t = useT();
    return (
    <Card aria-busy="true" className="flex items-center justify-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-10 text-gray-400">
        <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-teal-400" />
        <span>{t('propicks.tabs.loadingView')}</span>
    </Card>
    );
};

const RadarGlobalView = dynamic(() => import('./RadarGlobalView'), { loading: TabFallback });
const RadarDcaView = dynamic(() => import('./RadarDcaView'), { loading: TabFallback });
const GemsView = dynamic(() => import('./GemsView'), { loading: TabFallback });
const DeepValueView = dynamic(() => import('./DeepValueView'), { loading: TabFallback });
const PaperTradingView = dynamic(() => import('./PaperTradingView'), { loading: TabFallback });
const MonthlyRebalanceView = dynamic(() => import('./MonthlyRebalanceView'), { loading: TabFallback });
const StrategyFactsheet = dynamic(() => import('./StrategyFactsheet'), { loading: TabFallback });
const TrackRecordView = dynamic(() => import('./TrackRecordView'), { loading: TabFallback });
const TrackRecordNotice = dynamic(() => import('./TrackRecordNotice'));
const StrategySelector = dynamic(() => import('./StrategySelector'), { loading: TabFallback });
const WalkForwardResults = dynamic(() => import('./WalkForwardResults'), { loading: TabFallback });
const DcaBacktestPanel = dynamic(() => import('./DcaBacktestPanel'), { loading: TabFallback });

// replaceState no regenera los metadatos de Next. Conservar el sufijo del
// layout y no tocar el título si ya pertenece a otro documento.
function syncPageTitle(previous: string, next: string) {
    if (previous !== next && document.title.startsWith(previous)) {
        document.title = next + document.title.slice(previous.length);
    }
}

interface ProPicksTabsProps {
    headers?: { overview: ReactNode; dca: ReactNode };
    initialTab?: ProPicksTab;
    radarOnly?: boolean;
    initialStrategy?: string;
    strategies: Array<{ id: string; name: string; description: string }>;
    initialPicks: ProPick[];
    generatedAt?: string;
    passedCount?: number | null;
    /** Tamaño del universo del mismo run que generatedAt (ronda A11). */
    universeSize?: number | null;
    initialFollowedSymbols?: string[];
    /** Selección publicada por otro tenant: se muestra con aviso. */
    shared?: boolean;
}

export default function ProPicksTabs(props: ProPicksTabsProps) {
    return props.radarOnly ? <RadarOnlyTabs {...props} /> : <ProPicksTabsContent {...props} />;
}

function RadarOnlyTabs(props: ProPicksTabsProps) {
    const router = useRouter();
    return <ProPicksTabsContent {...props} navigateFromRadar={(href) => router.push(href, { scroll: false })} />;
}

function ProPicksTabsContent({ headers, strategies, initialPicks, generatedAt, passedCount = null, universeSize = null, initialTab = 'picks', navigateFromRadar, initialStrategy, initialFollowedSymbols = [], shared = false }: ProPicksTabsProps & { navigateFromRadar?: (href: string) => void }) {
    const locale = useLocale();
    const t = useT();
    const merged = mergeStrategies(strategies).map((s) => localizeStrategy(s, locale, t));
    const [activeTab, setActiveTab] = useState<ProPicksTab>(initialTab);
    // Tres grupos visibles; los antiguos tabs viven como subvistas dentro de
    // su grupo para no perder ningun flujo.
    const topTab = activeTab === 'estrategia' ? 'estrategia' : activeTab === 'backtest' || activeTab === 'paper' ? 'backtest' : 'picks';
    const [dcaRequest, setDcaRequest] = useState<DcaRequestState>('idle');
    // Keep the form and the in-flight result together after the first visit.
    const [dcaVisited, setDcaVisited] = useState(initialTab === 'backtest');
    const [currentStrategy, setCurrentStrategy] = useState<string>(initialStrategy ?? merged[0]?.id ?? 'adaptive');
    const [walkForward, setWalkForward] = useState<WalkForwardBacktestResult | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // El motor walk-forward NO se dispara al montar: se lanza la primera vez
    // que se abre la pestaña de Backtesting (o con «Ejecutar backtest»).
    // Antes costaba una corrida completa a quien solo quería ver los Picks.
    const backtestStarted = useRef(false);
    // F383: los picks iniciales (ranking global del embudo) NO se asocian a
    // ninguna estrategia; cada estrategia, también la inicial, carga los suyos
    // por la ruta strategy-aware. Nunca se exportan picks de otra estrategia.
    const [picksByStrategy, setPicksByStrategy] = useState<Record<string, { picks: ProPick[]; asOf: string | null }>>({});
    const [strategyPicksError, setStrategyPicksError] = useState<string | null>(null);
    // Corte del run que alimenta la selección vigente; sube desde Selección IA
    // cuando una generación/actualización trae un run distinto.
    const [latestRunAsOf, setLatestRunAsOf] = useState<string | null>(generatedAt ?? null);

    // Un run nuevo invalida los picks cacheados de TODAS las estrategias: se
    // calculan del último run del embudo, así que el corte viejo ya no es el
    // vigente. Sin esto, tras «Generar selección ahora» el rebalanceo seguía
    // mostrando los picks del run anterior (o «0 valores» si no había run).
    const handleRunUpdated = (asOf: string | null) => {
        setLatestRunAsOf(asOf);
        setPicksByStrategy({});
        setStrategyPicksError(null);
    };

    const availableIds = new Set(strategies.map((s) => s.id));
    const currentMerged = merged.find((s) => s.id === currentStrategy)
        ?? strategies.find((s) => s.id === currentStrategy)
        ?? merged[0];
    const currentAvailable = currentMerged ? availableIds.has(currentMerged.id) : false;

    const backtestBusy = useRef(false);
    const responseExpired = useRef(false);
    const [reloadRequired, setReloadRequired] = useState(false);
    const runBacktest = async () => {
        // Wait for the server's 45s prefetch budget first. This fallback bounds
        // the entire wait; it does not claim that the server stopped working.
        if (backtestBusy.current || responseExpired.current || dcaRequest !== 'idle') return;
        backtestBusy.current = true;
        setLoading(true);
        setError(null);
        setWalkForward(null);
        let timer: ReturnType<typeof setTimeout> | undefined;
        try {
            const timeout = new Promise<{ timeout: 'response' }>((resolve) => {
                timer = setTimeout(() => resolve({ timeout: 'response' }), 60_000);
            });
            const output = await Promise.race([runWalkForwardBacktest(), timeout]);
            if ('timeout' in output) {
                if (output.timeout === 'response') {
                    // Next can queue another server action behind an unanswered
                    // one. A full navigation resets the queue in this document.
                    responseExpired.current = true;
                    setReloadRequired(true);
                }
                setError(t(output.timeout === 'price_prefetch'
                    ? 'propicks.tabs.backtestPriceTimeout'
                    : 'propicks.tabs.backtestTimeout'));
            } else if ('error' in output) {
                setError(output.error);
            } else {
                setWalkForward(output);
            }
        } catch {
            setError(t('propicks.tabs.backtestError'));
        } finally {
            clearTimeout(timer);
            backtestBusy.current = false;
            setLoading(false);
        }
    };

    // La pestaña y la estrategia comparten una entrada de historial. No
    // recargar todo el embudo al cambiar una selección local.
    const saveView = (tab: ProPicksTab, strategyId: string) => {
        const url = new URL(window.location.href);
        if (tab === 'picks') url.searchParams.delete('tab');
        else url.searchParams.set('tab', tab);
        if (tab === 'estrategia') url.searchParams.set('strategy', strategyId);
        else url.searchParams.delete('strategy');
        window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    };

    const handleTabChange = (tab: ProPicksTab) => {
        if (navigateFromRadar && (tab === 'picks' || tab === 'estrategia')) {
            // El radar no trae la selección ni el catálogo: obtener sus
            // datos reales al entrar, sin pintar un vacío provisional.
            const url = new URL(window.location.href);
            if (tab === 'picks') url.searchParams.delete('tab');
            else url.searchParams.set('tab', tab);
            url.searchParams.delete('strategy');
            navigateFromRadar(url.pathname + url.search + url.hash);
            return;
        }
        syncPageTitle(
            t(activeTab === 'oportunidades' ? 'propicks.tabs.dca' : 'propicks.page.title'),
            t(tab === 'oportunidades' ? 'propicks.tabs.dca' : 'propicks.page.title'),
        );
        setActiveTab(tab);
        if (tab === 'backtest') setDcaVisited(true);
        saveView(tab, currentStrategy);
        // El backtest arranca al entrar en su pestaña, una sola vez: es la
        // respuesta a un evento, no un efecto.
        if (tab === 'backtest' && !backtestStarted.current) {
            backtestStarted.current = true;
            void runBacktest();
        }
    };

    const handleStrategyChange = (strategyId: string) => {
        setCurrentStrategy(strategyId);
        saveView('estrategia', strategyId);
        setStrategyPicksError(null);
    };

    const cachedStrategyPicks = picksByStrategy[currentStrategy];
    const strategyPicks = cachedStrategyPicks?.asOf === latestRunAsOf ? cachedStrategyPicks.picks : undefined;
    useEffect(() => {
        // No enriquecer otra pestaña hasta que el usuario la abra.
        if (activeTab !== 'estrategia') return;
        // Cache válida solo si viene del mismo run que la selección vigente.
        if (cachedStrategyPicks !== undefined && cachedStrategyPicks.asOf === latestRunAsOf) return;
        let cancelled = false;
        generateProPicksForStrategy(currentStrategy)
            .then((picks) => {
                if (cancelled) return;
                // Otra ejecución puede haberse publicado desde que se abrió
                // Selección IA. No entregar ni guardar una mezcla de cortes:
                // escribir una caché que el efecto rechaza lo relanzaría en bucle.
                const asOf = latestRunAsOf ?? picks[0]?.asOf ?? null;
                if (picks.some((pick) => !pick.asOf || pick.asOf !== asOf)) {
                    setStrategyPicksError(createTranslator(locale)('propicks.tabs.strategyRunChanged'));
                    return;
                }
                // Si la página no tenía corte, el primero coherente reemplaza
                // las entradas vacías sin fecha, no la selección global.
                if (asOf !== latestRunAsOf) setLatestRunAsOf(asOf);
                setStrategyPicksError(null);
                setPicksByStrategy((prev) => ({
                    ...(asOf === latestRunAsOf ? prev : {}),
                    [currentStrategy]: { picks, asOf },
                }));
            })
            .catch(() => {
                if (!cancelled) setStrategyPicksError(createTranslator(locale)('propicks.tabs.strategyPicksError'));
            });
        return () => {
            cancelled = true;
        };
    }, [activeTab, currentStrategy, cachedStrategyPicks, latestRunAsOf, locale]);

    return (<>
        {activeTab === 'oportunidades' ? headers?.dca : headers?.overview}
        <Tabs value={topTab} onValueChange={(tab) => handleTabChange(tab === 'picks' ? 'picks' : tab === 'backtest' ? 'backtest' : 'estrategia')} className="mt-6 w-full min-w-0">
            {shared ? (
                <p role="status" className="mb-3 rounded-lg border border-gray-700/50 bg-gray-800/20 p-3 text-sm text-gray-300">
                    {t('propicks.page.sharedSelection')}
                </p>
            ) : null}
            {/* En movil las pestañas envuelven a dos filas: antes se cortaban a
                media palabra («Estrategia y rebalanc…») y el resto solo se
                alcanzaba por scroll horizontal sin affordance. Todos los
                triggers son alcanzables con flechas (tablist de Radix). */}
            <TabsList
                aria-label={t('propicks.tabs.ariaLabel')}
                className="min-w-0 border-gray-700 bg-gray-800 pb-2 text-gray-400 sm:w-auto sm:pb-[3px]"
            >
                <TabsTrigger value="picks" className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2.5 text-sm data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300 sm:px-3">
                    {t('propicks.tabs.picks')}
                </TabsTrigger>
                <TabsTrigger value="estrategia" className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2.5 text-sm data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300 sm:px-3">
                    {t('propicks.tabs.strategy')}
                </TabsTrigger>
                <TabsTrigger value="backtest" className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2.5 text-sm data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300 sm:px-3">
                    {t('propicks.tabs.backtest')}
                </TabsTrigger>
            </TabsList>

            {/* forceMount: Radix desmonta el panel inactivo y EnhancedProPicksContent
                se sembraba con initialPicks del SSR; al generar/actualizar la
                selección y volver a la pestaña el estado se perdía (reproducido
                en prod 2026-10-19). Montado siempre, la selección y los filtros
                sobreviven al cambio de pestaña.
                Pero @radix-ui/react-tabs 1.2.1 calcula `hidden: !present`: con
                forceMount present es siempre true y el panel quedaba VISIBLE en
                las 5 pestañas (la parrilla de picks encima/debajo del contenido
                propio, Tester 6). contentProps se expande después, así que este
                `hidden` explícito manda: montado siempre, visible solo en su
                pestaña. */}
            <TabsContent value="picks" forceMount hidden={topTab !== 'picks'} className="mt-6">
                {/* flex-wrap como la TabsList superior: con nowrap la última
                    pestaña («Oportunidades») quedaba recortada en móvil
                    (auditorías 9/10/11). Son 5 pastillas cortas: envuelven. */}
                <div role="group" aria-label={t('propicks.tabs.picks')} className="mb-4 flex flex-wrap gap-2 pb-1">
                    {([
                        ['picks', 'propicks.tabs.picksView'],
                        ['joyas', 'propicks.tabs.gems'],
                        ['deepvalue', 'propicks.tabs.deepValue'],
                        ['radar', 'propicks.tabs.radar'],
                        ['oportunidades', 'propicks.tabs.dca'],
                    ] as const).map(([view, key]) => (
                        <button
                            key={view}
                            type="button"
                            onClick={() => handleTabChange(view)}
                            aria-pressed={activeTab === view}
                            className={`inline-flex min-h-11 shrink-0 items-center rounded-lg px-3 py-1.5 text-sm transition-colors ${activeTab === view ? 'bg-surface-2 font-medium text-gray-50 ring-1 ring-inset ring-gray-700/70' : 'text-gray-400 hover:bg-surface-2/60 hover:text-gray-100'}`}
                        >
                            {t(key)}
                        </button>
                    ))}
                </div>
                {/* Sin historial vencido junto a la recomendación, no solo
                    en la pestaña Backtest: la selección de hoy no debe
                    leerse como probada si aún no venció ningún 90 días. */}
                {(!navigateFromRadar || activeTab !== 'oportunidades') && <TrackRecordNotice />}
                {!navigateFromRadar && <div hidden={activeTab !== 'picks'}><EnhancedProPicksContent initialPicks={initialPicks} generatedAt={generatedAt} initialPassedCount={passedCount} initialUniverseSize={universeSize} initialFollowedSymbols={initialFollowedSymbols} onRunUpdated={handleRunUpdated} /></div>}
                {activeTab === 'joyas' && <GemsView />}
                {activeTab === 'deepvalue' && <DeepValueView />}
                {activeTab === 'radar' && <RadarGlobalView />}
                {activeTab === 'oportunidades' && <RadarDcaView />}
            </TabsContent>

            {/* Selector + ficha + rebalanceo son la MISMA estrategia con dos
                lecturas: el `currentStrategy` que elige el selector es el que
                gobierna el rebalanceo mensual de abajo. Partirlos en dos
                pestañas obligaba a saltar para ver si el rebalanceo que se
                leía era el de la estrategia elegida. */}
            <TabsContent value="estrategia" className="mt-6 space-y-4">
                <Card className="flex min-w-0 flex-col gap-4 p-4 md:flex-row md:items-center md:justify-between">
                    <StrategySelector
                        strategies={strategies.map((s) => localizeStrategy(s, locale, t))}
                        catalog={STRATEGY_CATALOG.map((s) => localizeStrategy(s, locale, t))}
                        currentStrategy={currentStrategy}
                        onStrategyChange={handleStrategyChange}
                    />
                </Card>

                {/* RM-18: la ficha recibe el backtest walk-forward GLOBAL ya
                    calculado en la pestaña (baseline momentum-only): sin él la
                    ficha solo decía «sin datos» pese a existir la corrida. Sin
                    visitar Backtesting no hay run y la ficha lo declara, sin
                    disparar cálculo alguno. */}
                {currentMerged && (
                    <StrategyFactsheet
                        strategyId={currentMerged.id}
                        name={currentMerged.name}
                        description={currentMerged.description}
                        available={currentAvailable}
                        backtest={walkForward}
                        loading={loading}
                        error={error}
                    />
                )}

                <MonthlyRebalanceView
                    key={currentStrategy}
                    currentPicks={strategyPicks ?? []}
                    picksStatus={strategyPicks !== undefined ? 'ready' : strategyPicksError ? 'error' : 'loading'}
                    picksError={strategyPicksError}
                    strategyId={currentStrategy}
                    strategyName={currentMerged?.name}
                />
            </TabsContent>

            <TabsContent value="backtest" forceMount hidden={topTab !== 'backtest'} className="mt-6 space-y-4">
                {/* flex-wrap como la fila de picks: con nowrap la última
                    pastilla quedaba recortada en móvil (auditorías 9/10/11). */}
                <div role="group" aria-label={t('propicks.tabs.backtest')} className="flex flex-wrap gap-2 pb-1">
                    {([['backtest', 'propicks.tabs.backtest'], ['paper', 'propicks.tabs.paper']] as const).map(([view, key]) => (
                        <button key={view} type="button" onClick={() => handleTabChange(view)} aria-pressed={activeTab === view} className={`inline-flex min-h-11 shrink-0 items-center rounded-lg px-3 py-1.5 text-sm transition-colors ${activeTab === view ? 'bg-surface-2 font-medium text-gray-50 ring-1 ring-inset ring-gray-700/70' : 'text-gray-400 hover:bg-surface-2/60 hover:text-gray-100'}`}>{t(key)}</button>
                    ))}
                </div>
                {activeTab === 'backtest' && (<>
                {/* Walk-forward ANTES del track record (vivo A12 2026-12-11):
                    la tabla de 717 filas enterraba el unico backtest medido
                    (neto -7,57 % vs SPY +7,23 %) y su advertencia de alcance.
                    El track record va despues, colapsado por defecto. */}
                <Card className="flex min-w-0 flex-col gap-4 p-4 md:flex-row md:items-center md:justify-between">
                    <span className="flex items-center gap-1 text-sm font-medium text-gray-200">
                        {t('propicks.tabs.backtest')}
                        <InfoTip label={t('propicks.tabs.backtest')}>
                            <p>{t('propicks.tabs.baselineNote')}</p>
                        </InfoTip>
                    </span>
                    <Button
                        onClick={() => runBacktest()}
                        disabled={loading || reloadRequired || dcaRequest !== 'idle'}
                        aria-busy={loading}
                        className="h-11 w-full gap-2 md:w-auto"
                    >
                        {loading ? (
                            <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                        ) : (
                            <Play aria-hidden="true" className="h-4 w-4" />
                        )}
                        {loading ? t('propicks.tabs.calculating') : t('propicks.tabs.runBacktest')}
                    </Button>
                </Card>

                {error && (
                    <Card className="rounded-lg border border-red-700 bg-red-900/20 p-6 text-center">
                        <p className="text-red-400" role="alert">{error}</p>
                        {reloadRequired ? (
                            // A plain anchor intentionally leaves the current App Router document.
                            <Button asChild className="mt-4 min-h-11 w-full whitespace-normal sm:w-auto">
                                <a href="/propicks?tab=backtest">{t('propicks.tabs.backtestReload')}</a>
                            </Button>
                        ) : <Button
                            onClick={() => runBacktest()}
                            disabled={loading || dcaRequest !== 'idle'}
                            aria-busy={loading}
                            className="mt-4 h-11 w-full gap-2 sm:w-auto"
                        >
                            {loading ? (
                                <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                            ) : (
                                <Play aria-hidden="true" className="h-4 w-4" />
                            )}
                            {t('common.actions.retry')}
                        </Button>}
                    </Card>
                )}

                {loading && !walkForward && (
                    <Card aria-busy="true" className="flex items-center justify-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-10 text-gray-400">
                        <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-teal-400" />
                        <span>{t('propicks.tabs.backtestLoading')}</span>
                    </Card>
                )}

                {walkForward && !loading && <WalkForwardResults result={walkForward} />}

                {!loading && !error && !walkForward && (
                    <Card className="flex flex-col items-center gap-3 p-10 text-gray-500">
                        <BarChart3 aria-hidden="true" className="h-10 w-10 text-gray-500" />
                        <p className="text-sm">{t('propicks.tabs.backtestEmpty')}</p>
                    </Card>
                )}

                {/* Track record vivo de las selecciones reales (snapshots
                    mensuales point-in-time), despues del walk-forward y
                    colapsado por defecto: 717 filas sin buscador ni
                    paginacion no pueden ir por delante del backtest. */}
                <TrackRecordView />

                </>)}
                {dcaVisited && (
                    <div hidden={activeTab !== 'backtest'}>
                        <DcaBacktestPanel requestState={dcaRequest} onRequestState={setDcaRequest} unavailable={loading || reloadRequired} unavailableNote={loading ? t('propicks.dcaBacktest.unavailableWalkforward') : reloadRequired ? t('propicks.dcaBacktest.unavailableReload') : undefined} />
                    </div>
                )}
                {activeTab === 'paper' && <PaperTradingView locale={locale} />}
            </TabsContent>
        </Tabs>
    </>);
}
