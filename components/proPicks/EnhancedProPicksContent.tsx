'use client';

import { useMemo, useRef, useState } from 'react';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import Link from 'next/link';
import { TrendingUp, Sparkles, ArrowRight, Loader2, RefreshCw, Clock, Plus, Check } from 'lucide-react';
import EnhancedProPicksFilters, { ProPicksFilters } from './EnhancedProPicksFilters';
import { generateEnhancedProPicksWithRun, type ProPick } from '@/lib/actions/proPicks.actions';
import { generateFunnelRunNow } from '@/lib/actions/propicks-funnel.actions';
import { allNeutralCategory, categoryDisplay } from '@/lib/propicks/category-display';
import { CATEGORY_KEYS, categoryNeutralNote } from './category-display';
import { reasonDisplayText } from './monthlyRebalance';
import { addToWatchlist, removeFromWatchlist } from '@/lib/actions/watchlist.actions';
import { metricLabel } from '@/lib/research/metric-labels';
import { etiquetaSector } from '@/lib/labels';
import { companyDisplayName } from '@/lib/company-display';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { toast } from 'sonner';

const SORT_LABEL_KEYS = {
    score: 'propicks.content.sort.score',
    momentum: 'propicks.content.sort.momentum',
    value: 'propicks.content.sort.value',
    growth: 'propicks.content.sort.growth',
    profitability: 'propicks.content.sort.profitability',
} as const satisfies Record<ProPicksFilters['sortBy'], string>;

/** Presupuesto de la generación del embudo (A13): sin él, si la acción se
    queda colgada el usuario se queda en «cargando» sin plazo ni error.
    Joyas/Backtest ya usan este patrón (GemsView, ProPicksTabs). */
const PROPICKS_GENERATE_TIMEOUT_MS = 60_000;

/**
 * Acota la espera de una acción de servidor: si la acción se queda colgada
 * (cola de Next, transporte sin respuesta), la espera termina en error
 * declarado en vez de dejar la vista en «cargando» para siempre. Devuelve
 * null al agotar el presupuesto; la promesa perdedora sigue su curso sin
 * tocar el estado. Mismo patrón que GemsView/ProPicksTabs.
 */
function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | null> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
    });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

// Date.parse normalizes some impossible dates, so verify the civil day first.
function isValidRunDate(value: string | null): value is string {
    if (typeof value !== 'string') return false;
    const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d))?$/.exec(value);
    if (!match || match[0] !== value || !Number.isFinite(Date.parse(value))) return false;
    const [, year, month, day] = match;
    const civilDay = `${year}-${month}-${day}`;
    const utcDay = new Date(`${civilDay}T00:00:00.000Z`);
    return Number.isFinite(utcDay.getTime()) && utcDay.toISOString().slice(0, 10) === civilDay;
}

interface EnhancedProPicksContentProps {
    initialPicks: ProPick[];
    generatedAt?: string;
    initialPassedCount?: number | null;
    /** Tamaño del universo del mismo run que generatedAt (ronda A11). */
    initialUniverseSize?: number | null;
    initialFollowedSymbols?: string[];
    /** Avisa al contenedor cuando la selección visible pasa a venir de otro run
     *  (generación o actualización): invalida los picks cacheados por estrategia
     *  para que «Estrategia y rebalanceo» no muestre el run viejo (o 0 valores). */
    onRunUpdated?: (asOf: string | null) => void;
}

export default function EnhancedProPicksContent({ initialPicks, generatedAt, initialPassedCount = null, initialUniverseSize = null, initialFollowedSymbols = [], onRunUpdated }: EnhancedProPicksContentProps) {
    const t = useT();
    const locale = useLocale();
    const { formatNumber, formatPercent, formatPrice, formatUserDate, formatUserDateTime } = useFormat();
    const sectorLabel = (sector: string) => (locale === 'en' ? sector : etiquetaSector(sector));
    const [picks, setPicks] = useState<ProPick[]>(initialPicks);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [refreshStatus, setRefreshStatus] = useState<string | null>(null);
    const [lastGenerated, setLastGenerated] = useState<string | null>(generatedAt || null);
    const [passedCount, setPassedCount] = useState<number | null>(initialPassedCount);
    const [universeSize, setUniverseSize] = useState<number | null>(initialUniverseSize);
    const [filters, setFilters] = useState<ProPicksFilters>({
        timePeriod: 'month',
        limit: 20,
        minScore: 70,
        sector: 'all',
        sortBy: 'score',
    });
    // Los controles son un borrador; solo una respuesta válida cambia el corte visible.
    const [appliedFilters, setAppliedFilters] = useState<ProPicksFilters>(filters);
    const requestInFlight = useRef(false);
    const [followed, setFollowed] = useState<Record<string, boolean>>(() =>
        Object.fromEntries(initialFollowedSymbols.map((s) => [s.trim().toUpperCase(), true])),
    );
    const [following, setFollowing] = useState<string | null>(null);

    // «Siguiendo» es un toggle real (vivo A12): antes era un boton
    // deshabilitado sin forma de dejar de seguir desde aqui. El boton vive
    // FUERA del <Link> de la tarjeta (ver abajo): un boton dentro de un
    // enlace es HTML invalido y dos controles anidados.
    const handleFollow = async (e: React.MouseEvent, symbol: string, company: string) => {
        e.preventDefault();
        e.stopPropagation();
        const key = symbol.trim().toUpperCase();
        if (following) return;
        const wasFollowed = Boolean(followed[key]);
        setFollowing(symbol);
        try {
            if (wasFollowed) {
                const res = await removeFromWatchlist(symbol);
                if (res.success) {
                    setFollowed((prev) => {
                        const next = { ...prev };
                        delete next[key];
                        return next;
                    });
                    toast.success(t('propicks.content.followRemoved', { symbol }));
                } else {
                    toast.error(t('propicks.content.unfollowError'));
                }
            } else {
                const res = await addToWatchlist(symbol, company);
                if (res.success) {
                    setFollowed((prev) => ({ ...prev, [key]: true }));
                    toast.success(t('propicks.content.followAdded', { symbol }));
                } else {
                    toast.error(t('propicks.content.followError'));
                }
            }
        } catch {
            toast.error(t(wasFollowed ? 'propicks.content.unfollowError' : 'propicks.content.followError'));
        } finally {
            setFollowing(null);
        }
    };

    const loadPicksWith = async (requestedFilters: ProPicksFilters) => {
        // El ref cierra también dos clics antes del siguiente render de React.
        if (requestInFlight.current) return;
        requestInFlight.current = true;
        setLoading(true);
        setError(null);
        setRefreshStatus(null);
        try {
            // Mismo presupuesto que la generación (A14): «Actualizar» y
            // «Aplicar filtros» también podían quedarse en «cargando» para
            // siempre si la acción se colgaba; #8015 solo acotó generar.
            const result = await withTimeout(generateEnhancedProPicksWithRun(requestedFilters), PROPICKS_GENERATE_TIMEOUT_MS);
            if (result === null) {
                setError(t('propicks.content.refreshError'));
                return;
            }
            setPicks(result.picks);
            if (result.runAsOf !== lastGenerated) onRunUpdated?.(result.runAsOf);
            setLastGenerated(result.runAsOf);
            setPassedCount(result.passedCount);
            setUniverseSize(result.universeSize);
            setAppliedFilters(requestedFilters);
            setRefreshStatus(result.picks.length
                ? t(result.picks.length === 1 ? 'propicks.content.queriedOne' : 'propicks.content.queriedOther', { count: result.picks.length })
                // Mensaje honesto del 0: distingue "tus filtros excluyen todo"
                // de "el embudo no seleccionó nada", que no es fallo del usuario.
                : result.passedCount
                    ? t('propicks.content.queriedNoneFiltered', { count: result.passedCount })
                    : t('propicks.content.queriedNone'));
        } catch {
            setError(t('propicks.content.refreshError'));
        } finally {
            requestInFlight.current = false;
            setLoading(false);
        }
    };

    const loadPicks = async () => loadPicksWith({ ...filters });
    const handleApplyFilters = loadPicks;
    const handleRefresh = loadPicks;
    const tryLowerScore = (score: number) => {
        const next = { ...filters, minScore: score };
        setFilters(next);
        void loadPicksWith(next);
    };

    // Sin ningún run publicado, «Actualizar» relee una lista vacía: la acción
    // real es ejecutar el embudo (POST /api/propicks/runs) y consultar después.
    const handleGenerateRun = async () => {
        if (requestInFlight.current) return;
        requestInFlight.current = true;
        setLoading(true);
        setError(null);
        setRefreshStatus(null);
        try {
            const run = await withTimeout(generateFunnelRunNow(), PROPICKS_GENERATE_TIMEOUT_MS);
            if (run === null) {
                // La generación sigue su curso en el servidor (el run puede
                // completarse y el reintento lo leerá); aquí solo se declara
                // que no respondió en plazo, sin dejar «cargando» para siempre.
                setError(t('propicks.content.generateTimeout'));
                return;
            }
            if ('error' in run) {
                setError(t('propicks.content.generateError'));
                return;
            }
            setRefreshStatus(run.passed_count > 0
                ? run.passed_count === 1
                    ? t('propicks.content.generatedOne')
                    : t('propicks.content.generatedOther', { count: run.passed_count })
                : t('propicks.content.generatedNone', { universe: run.universe_size }));
            requestInFlight.current = false;
            setLoading(false);
            await loadPicks();
            return;
        } catch {
            setError(t('propicks.content.generateError'));
        } finally {
            requestInFlight.current = false;
            setLoading(false);
        }
    };

    const formatLastGenerated = (isoString: string | null) => {
        if (!isoString) return null;
        // formatUserDateTime fija la zona (Europe/Madrid): el SSR corre en UTC y
        // el navegador en hora local, sin timeZone el texto difiere y React
        // rompe la hidratación (F23, #418).
        return formatUserDateTime(isoString);
    };

    const neutralNote = useMemo(() => {
        const missingByCategory = Object.fromEntries(CATEGORY_KEYS.map((key) => [
            key,
            picks.filter((pick) => categoryDisplay(pick, key).kind === 'neutral').length,
        ]));
        return categoryNeutralNote(missingByCategory, picks.length, locale, t);
    }, [picks, locale, t]);

    // Un run existente con 0 candidatos aptos NO ofrece «Actualizar»: releer
    // el mismo run vacío no cambia nada. La acción real es generar una
    // selección nueva y la etiqueta tiene que decirlo. Una sola condición
    // gobierna acción y etiqueta: antes el botón decía «Actualizar selección»
    // pero lanzaba el embudo entero (handleGenerateRun).
    const lastRunLabel = isValidRunDate(lastGenerated) ? formatLastGenerated(lastGenerated) : null;
    const emptyStateNeedsRun = !lastGenerated || passedCount === 0;

    const getScoreColor = (score: number) => {
        if (score >= 80) return 'text-green-400 bg-green-500/10 border-green-500/20';
        if (score >= 70) return 'text-teal-400 bg-teal-500/10 border-teal-500/20';
        return 'text-gray-500 bg-gray-500/10 border-gray-600/20';
    };

    // Tinta oscura sobre el sólido: blanco sobre green-500/teal-500/yellow-500
    // da 2,2-3,7:1 (suspende AA en texto pequeño); gray-900 da 5,3-9,2:1.
    const getGradeColor = (grade: string) => {
        if (grade.startsWith('A')) return 'bg-green-500 text-gray-900';
        if (grade.startsWith('B')) return 'bg-teal-500 text-gray-900';
        return 'bg-gray-500 text-gray-900';
    };

    return (
        <div className="grid w-full min-w-0 grid-cols-1 gap-4 sm:gap-6 xl:grid-cols-[18rem_minmax(0,1fr)]">
            {/* Sidebar con filtros */}
            <div className="min-w-0">
                <EnhancedProPicksFilters
                    filters={filters}
                    disabled={loading}
                    // F184: ordenar por una categoría neutral en TODOS los
                    // picks del run es ordenar por una constante (50): la
                    // opción se deshabilita y se etiqueta n/d.
                    neutralSorts={(['momentum', 'value'] as const).filter((key) => allNeutralCategory(picks, key))}
                    onFiltersChange={setFilters}
                    onApply={handleApplyFilters}
                />

                {/* Estado de la consulta (sin boton propio): «Aplicar filtros»
                    ya relee la seleccion con los filtros actuales, asi que un
                    segundo boton «Actualizar seleccion» duplicaba la accion
                    (vivo A12: dos botones que parecen hacer lo mismo). El
                    reintento tras error y el vacio siguen usando handleRefresh. */}
                <div className="mt-4">
                    <p aria-live="polite" role="status" className="text-sm text-gray-300">
                        {loading ? t('propicks.content.querying') : refreshStatus}
                    </p>
                    {lastRunLabel && (
                        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-gray-400">
                            <Clock aria-hidden="true" className="h-3 w-3" />
                            <span>{t('propicks.content.dataAsOf', { date: lastRunLabel })}</span>
                            {typeof universeSize === 'number' && Number.isInteger(universeSize) && universeSize >= 0 ? (
                                <span>{t('propicks.content.universeAsOf', { count: formatNumber(universeSize, { maximumFractionDigits: 0 }) })}</span>
                            ) : null}
                        </div>
                    )}
                </div>

            </div>

            {/* Resultados */}
            <div className="min-w-0">
                {/* Header */}
                <div className="mb-6">
                    <div className="flex items-center justify-between mb-2">
                        <div className="flex items-center gap-2">
                            <Badge variant="outline" className="text-teal-400 border-teal-400">
                                {picks.length > 0 ? t('propicks.content.top', { count: formatNumber(picks.length, { maximumFractionDigits: 0 }) }) : t('propicks.content.noSelection')}
                            </Badge>
                            {picks.length > 0 ? (
                                <InfoTip label={t('propicks.content.top', { count: formatNumber(picks.length, { maximumFractionDigits: 0 }) })}>
                                    <p>{t('propicks.content.dcfExcludedNote')}</p>
                                    <p>{t('propicks.content.marginNote')}</p>
                                    <p>{t('propicks.content.confidence')}: {t('propicks.content.confidenceNote')}</p>
                                    <p>{t('propicks.content.gradeLegend')}</p>
                                    {neutralNote ? <p>{neutralNote.marker} {neutralNote.text}</p> : null}
                                    <p>{t('propicks.content.naNote')}</p>
                                </InfoTip>
                            ) : null}
                        </div>
                        {loading && (
                            <div aria-busy="true" className="flex items-center gap-2 text-sm text-gray-400">
                                <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                                {t('propicks.content.processing')}
                            </div>
                        )}
                    </div>
                    {picks.length > 0 ? (
                        <>
                            <p className="max-w-prose text-sm text-gray-300">{t('propicks.content.researchLine')}</p>
                            <p className="mt-1 text-sm text-gray-400">
                                {t('propicks.content.appliedSummary', { score: appliedFilters.minScore, sort: t(SORT_LABEL_KEYS[appliedFilters.sortBy]) })}
                            </p>
                            {/* Corte explicado (auditoría 9fb0e4cc): se pedían
                                20 y salía «Top 12» sin decir por qué. Por
                                debajo del límite, las mostradas son TODAS las
                                que superan los filtros; en el límite, el corte
                                es la cantidad pedida y puede haber más. */}
                            <p className="mt-1 text-sm text-gray-400">
                                {picks.length < appliedFilters.limit
                                    ? t('propicks.content.cutBelowLimit', { limit: appliedFilters.limit, shown: picks.length, score: appliedFilters.minScore, sector: appliedFilters.sector !== 'all' ? t('propicks.content.sectorSuffix', { sector: sectorLabel(appliedFilters.sector) }) : '' })
                                    : t('propicks.content.cutAtLimit', { limit: appliedFilters.limit, shown: picks.length })}
                                {passedCount !== null && universeSize !== null ? ` ${t('propicks.content.passedBeforeFilters', { count: passedCount, universe: universeSize })}` : ''}
                            </p>
                        </>
                    ) : null}
                </div>

                {error && (
                    <Card className="p-6 rounded-lg border border-red-700 bg-red-900/20 mb-4 text-center">
                        <p className="text-red-400">{error}</p>
                        <p className="text-sm text-gray-400 mt-2">
                            {t('propicks.content.retryHint')}
                        </p>
                        <Button
                            onClick={handleRefresh}
                            disabled={loading}
                            aria-busy={loading}
                            className="mt-4 h-11 w-full gap-2 sm:w-auto"
                        >
                            {loading ? (
                                <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                            ) : (
                                <RefreshCw aria-hidden="true" className="h-4 w-4" />
                            )}
                            {t('common.actions.retry')}
                        </Button>
                    </Card>
                )}

                {picks.length === 0 && !error ? (
                    <Card className="p-8 text-center">
                        <Sparkles aria-hidden="true" className="h-12 w-12 mx-auto mb-4 text-gray-500" />
                        <p className="text-gray-300 font-medium">
                            {!lastGenerated ? t('propicks.noPublished') : passedCount === 0 ? t('propicks.noEligible') : t('propicks.noResults')}
                        </p>
                        <p className="text-sm text-gray-500 mt-2">
                            {!lastGenerated &&
                                t('propicks.content.emptyNoRun')}
                            {lastGenerated && !lastRunLabel && t('propicks.content.runDateUnavailable')}
                            {lastRunLabel && passedCount === 0 &&
                                t('propicks.content.emptyNoEligible', { date: lastRunLabel })}
                            {lastRunLabel && passedCount !== 0 &&
                                t('propicks.content.emptyFiltered', { date: lastRunLabel, score: appliedFilters.minScore, sector: appliedFilters.sector !== 'all' ? t('propicks.content.sectorSuffix', { sector: sectorLabel(appliedFilters.sector) }) : '' })}
                        </p>
                        <Button
                            onClick={emptyStateNeedsRun ? handleGenerateRun : handleRefresh}
                            disabled={loading}
                            aria-busy={loading}
                            className="mt-4 h-11 w-full gap-2 sm:w-auto"
                        >
                            {loading ? (
                                <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                            ) : (
                                <RefreshCw aria-hidden="true" className="h-4 w-4" />
                            )}
<span>{emptyStateNeedsRun ? (loading ? t('propicks.content.generating') : t('propicks.content.generateNow')) : (loading ? t('propicks.content.refreshing') : t('propicks.content.refresh'))}</span>
                        </Button>
                        {lastGenerated && passedCount !== 0 && appliedFilters.minScore > 50 ? (
                            <Button
                                onClick={() => tryLowerScore(50)}
                                disabled={loading}
                                variant="outline"
                                className="mt-2 h-11 w-full gap-2 sm:w-auto"
                            >
                                {t('propicks.content.tryLowerScore', { score: 50 })}
                            </Button>
                        ) : null}
                    </Card>
                ) : picks.length > 0 ? (
                    <div className="grid min-w-0 grid-cols-1 gap-4 md:grid-cols-2">
                        {picks.map((pick, index) => (
                            <Card
                                key={pick.symbol}
                                className="flex h-full min-w-0 flex-col p-4 transition-all duration-200 group [content-visibility:auto] [contain-intrinsic-size:auto_420px] hover:bg-gray-800 sm:p-5"
                            >
                                <Link
                                    href={`/research/${pick.symbol}`}
                                    className="block flex-1"
                                >
                                    <div className="mb-3 flex min-w-0 items-start justify-between gap-3">
                                        <div className="min-w-0 flex-1">
                                            <div className="flex items-center gap-2 mb-1">
                                                <span className="text-sm font-bold text-gray-400 px-2 py-1 bg-gray-900 rounded">
                                                    #{index + 1}
                                                </span>
                                                <h3 className="text-xl font-bold text-gray-100 group-hover:text-teal-400 transition-colors">
                                                    {pick.symbol}
                                                </h3>
                                                {pick.isStrongBuy && (
                                                    <span className="px-2 py-0.5 rounded text-sm font-bold text-gray-900 bg-gradient-to-r from-teal-500 to-emerald-500">
                                                        {t('propicks.content.gemBadge')}
                                                    </span>
                                                )}
                                                {!pick.isStrongBuy && (
                                                    <span className={`px-2 py-0.5 rounded text-sm font-bold ${getGradeColor(pick.grade)}`}>
                                                        {pick.grade}
                                                    </span>
                                                )}
                                            </div>
                                            <p className="line-clamp-1 min-w-0 break-words text-sm text-gray-400" title={companyDisplayName(pick.company, pick.symbol, locale)}>{companyDisplayName(pick.company, pick.symbol, locale)}</p>
                                            {pick.sector && (
                                                <p className="mt-1 break-words text-sm text-gray-400">{sectorLabel(pick.sector)}</p>
                                            )}
                                        </div>
                                        <div className={`text-right px-3 py-2 rounded-lg border ${getScoreColor(pick.score)}`}>
                                            <div className="text-3xl font-bold tabular-nums">
                                                {formatNumber(pick.score, { maximumFractionDigits: 1 })}
                                            </div>
                                            <div className="text-sm">{t('propicks.content.score')}</div>
                                        </div>
                                    </div>

                                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                                        {pick.currentPrice > 0 && pick.priceAsOf && pick.priceCurrency && (
                                            <div>
                                                <div className="text-2xl font-semibold tabular-nums text-gray-100">
                                                    {formatPrice(pick.currentPrice, pick.priceCurrency)}
                                                </div>
                                                <div className="text-sm text-gray-400">{t('propicks.content.recordedPrice', { date: formatUserDate(pick.priceAsOf) })}</div>
                                            </div>
                                        )}
                                        {pick.upsidePotential && pick.upsidePotential > 0 && (
                                            <div className="text-right">
                                                <div className={`text-2xl font-bold tabular-nums ${pick.upsidePotential > 15 ? 'text-emerald-400' : 'text-green-400'}`}>
                                                    {formatPercent(pick.upsidePotential, { fromRatio: false, digits: 1, signDisplay: 'always' })}
                                                </div>
                                                <div className="text-sm text-gray-400">{t('propicks.content.upside')}</div>
                                                <div className="text-sm text-gray-400 tabular-nums">
                                                    {pick.asOf
                                                        ? t('propicks.content.upsideCue', { date: formatUserDate(pick.asOf) })
                                                        : t('propicks.content.upsideCueNoDate')}
                                                </div>
                                            </div>
                                        )}
                                    </div>

                                    {/* Category Scores (F184: una categoría neutral en v1 se
                                        muestra n/d, nunca como un «50» que parece score real) */}
                                    <div className="grid grid-cols-3 gap-2 mb-1">
                                        {([
                                            { label: t('propicks.content.catValue'), key: 'value' as const },
                                            { label: t('propicks.content.catMomentum'), key: 'momentum' as const },
                                            { label: t('propicks.content.catProfitability'), key: 'profitability' as const },
                                        ]).map(({ label, key }) => {
                                            const display = categoryDisplay(pick, key);
                                            return (
                                                <div className="text-center" key={key}>
                                                    <div className="text-sm text-gray-400">{label}</div>
                                                    {display.kind === 'neutral' ? (
                                                        <div className="text-base font-semibold text-gray-400">{t('propicks.content.naMark')}</div>
                                                    ) : (
                                                        <div className={`text-base font-semibold tabular-nums ${display.value >= 70 ? 'text-green-400' : 'text-gray-400'}`}>
                                                            {formatNumber(display.value, { maximumFractionDigits: 1 })}
                                                        </div>
                                                    )}
                                                </div>
                                            );
                                        })}
                                    </div>
                                    {/* La nota N/D ya no se repite en cada tarjeta:
                                        vive una vez tras la (i) del Top. */}
                                    {/* Las advertencias de DCF y de confianza viven una sola
                                        vez en la cabecera (ver arriba): repetirlas en las 20
                                        tarjetas eran 40 bloques identicos (vivo A12). */}
                                    <div className="mb-3 rounded-md border border-teal-500/20 bg-teal-500/5 px-3 py-2">
                                        <span className="text-sm text-gray-300">
                                            {t('propicks.content.confidence')}{' '}
                                            <span className="font-semibold text-teal-300">
                                                {pick.confidence === null
                                                    ? (typeof pick.facts['cobertura_score_pct'] === 'number'
                                                        ? t('propicks.content.confidenceCoverage', { pct: formatNumber(pick.facts['cobertura_score_pct'], { maximumFractionDigits: 0 }) })
                                                        : t('common.na'))
                                                    : `${formatNumber(pick.confidence, { maximumFractionDigits: 0 })}/100`}
                                            </span>
                                        </span>
                                    </div>

                                    {pick.confidenceReasons.length > 0 && (
                                        <div className="space-y-1.5 mb-3">
                                            <p className="text-sm font-semibold text-gray-300">{t('propicks.content.whyPick')}</p>
                                            {pick.confidenceReasons.slice(0, 3).map((reason, reasonIndex) => (
                                                <div key={reasonIndex} className="flex min-w-0 items-start gap-2 text-sm text-gray-200" title={`${t('propicks.rebalance.verifiedTitle')}: ${metricLabel(reason.metric, locale)} = ${reason.value}`}>
                                                    <TrendingUp aria-hidden="true" className="h-3 w-3 text-teal-400 flex-shrink-0 mt-0.5" />
                                                    <span className="line-clamp-1 min-w-0 break-words">{reasonDisplayText(reason.text, locale)}</span>
                                                </div>
                                            ))}
                                        </div>
                                    )}

                                </Link>
                                {/* Pie FUERA del enlace de la tarjeta (vivo A12):
                                    un boton dentro de un <Link> son dos controles
                                    anidados (HTML invalido). «Seguir» es ahora un
                                    toggle real: deja de seguir desde aqui. */}
                                <div className="flex items-center justify-between pt-3 border-t border-gray-700 mt-3">
                                    {(() => {
                                        const isFollowed = Boolean(followed[pick.symbol.trim().toUpperCase()]);
                                        return (
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        onClick={(e) => handleFollow(e, pick.symbol, pick.company)}
                                        disabled={following === pick.symbol}
                                        aria-busy={following === pick.symbol}
                                        aria-pressed={isFollowed}
                                        className="h-11 gap-1.5 text-sm text-gray-300 hover:text-teal-300"
                                    >
                                        {following === pick.symbol ? (
                                            <Loader2 aria-hidden="true" className="h-3 w-3 animate-spin" />
                                        ) : isFollowed ? (
                                            <Check aria-hidden="true" className="h-3 w-3 text-teal-400" />
                                        ) : (
                                            <Plus aria-hidden="true" className="h-3 w-3" />
                                        )}
                                        {isFollowed ? t('propicks.followed') : t('propicks.follow')}
                                    </Button>
                                        );
                                    })()}
                                    <Link
                                        href={`/research/${pick.symbol}`}
                                        className="inline-flex h-11 items-center gap-2 text-sm text-gray-300 group-hover:text-teal-300"
                                    >
                                        {t('propicks.content.viewAnalysis')}
                                        <ArrowRight aria-hidden="true" className="h-3 w-3" />
                                    </Link>
                                </div>
                            </Card>
                        ))}
                    </div>
                ) : null}
            </div>
        </div>
    );
}
