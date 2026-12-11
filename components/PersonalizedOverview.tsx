'use client';
import { changeToneClass, formatNumber as formatNumberFor, isValidCurrencyCode, naFor } from '@/lib/format';
import {
    DCF_CANDIDATE_LIMIT,
    dcfScopeNote,
    summarizeDcfProbe,
    type DcfScope,
} from '@/lib/overview/dcf-candidates';
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import IntentLink from '@/components/layout/IntentLink';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { ArrowRight, BellRing, CheckCircle2, Circle, CircleDashed, Eye, Gem, Wallet } from 'lucide-react';
import { PortfolioValueBreakdown } from '@/components/portfolio/PortfolioValueBreakdown';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { DcaLevelChip, useHoldingSignals } from '@/components/portfolio/HoldingSignals';
import { fairValueGapPercent, fairValueLabelText } from '@/lib/portfolio/holding-signals';
import { getPortfolioSummary, type PortfolioHolding, type PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { readCachedPortfolio, writeCachedPortfolio } from '@/lib/home/portfolio-cache';
import { readCachedWatchlist, writeCachedWatchlist } from '@/lib/home/watchlist-cache';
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
import { holdingDisplayMode } from '@/lib/portfolio/holding-display';
import { alertCardDestination, alertThesisHref } from '@/lib/alerts/card-destination';
import { alertCardCopy, alertCardIsPublishable, alertSummaryIsSourceHeadline } from '@/lib/alerts/card-copy';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { buildPortfolioInsight } from '@/lib/portfolio-insight';
import { visitedTickers } from '@/lib/research/visit-baseline';
import { isOnboardingComplete, markOnboardingComplete } from '@/lib/home/onboarding-completion';
import HomeAttention from '@/components/HomeAttention';

interface PersonalizedOverviewProps {
    userId: string;
    /** Bloque de servidor que se pinta entre Alertas y Watchlist (calendario). */
    afterAlerts?: ReactNode;
}

// Los tipos viven en la acción que los sirve (espejo antes copiado aquí);
// el import de tipos desde un 'use server' se borra al compilar.
type WatchlistItem = HomeWatchlistItem;
type UndervaluedStock = HomeOpportunity;

/** Valor justo único de una posición en el inicio: margen frente al precio y su fuente. */
function HomeFairValueHint({ holding, signals }: { holding: PortfolioHolding; signals: ReturnType<typeof useHoldingSignals> }) {
    const t = useT();
    const { formatNumber, formatPercent } = useFormat();
    if (signals === null) return null;
    const fair = signals.fairValues[holding.symbol.toUpperCase()];
    if (!fair) return <span className="text-xs text-gray-500">{t('home.fair.none')}</span>;
    const gap = fairValueGapPercent(holding.currentPrice, holding.nativeCurrency, fair);
    return (
        <span className="whitespace-nowrap text-xs text-gray-400 tabular-nums" title={t('home.fair.title', { label: fair.label })}>
            {t('home.fair.abbr')} {gap !== null ? formatPercent(gap, { fromRatio: false, digits: 0, signDisplay: 'always' }) : formatNumber(fair.value)}
            <span className="text-gray-500"> · {fair.source === 'tesis' ? t('home.fair.source.tesis') : fair.source === 'motor' ? t('home.fair.source.motor') : t('home.fair.source.orient')}</span>
        </span>
    );
}

/** El universo del screener es todo lo que devuelve /api/screeners/real por
 *  encima de este market cap. La tarjeta solo prueba las primeras
 *  DCF_CANDIDATE_LIMIT candidatas y lo dice (F65): no puede hablar en nombre
 *  de todo el universo. Antes se filtraba por `sector: 'Technology'`
 *  (duplicaba /screener?sector=Technology sin decirlo). */
const MIN_MARKET_CAP = 10_000_000_000;

/** La watchlist del inicio es una MIRADA: 3 filas y el resto vive en
 *  /watchlist, que es la página de la lista completa. Antes pintaba 5 filas
 *  sin decir cuántas quedaban fuera. */
const WATCHLIST_PREVIEW_LIMIT = 3;

/** Fichas de oportunidad que caben en la mirada del inicio. El bloque es el
 *  más caro (2 server actions por candidata) y la lista completa, con filtros,
 *  es /screener: 3 reachan para decidir por dónde mirar. Cuando se recorta se
 *  declara cuántas se dejan fuera. */
const OPPORTUNITY_TILE_LIMIT = 3;

/**
 * Secciones de reintento independientes: pulsar «Reintentar» en la tarjeta de
 * alertas ya no vuelve a pedir cartera, watchlist y los DCF (antes bastaba un
 * fallo de índices para relanzar las ~23 llamadas del inicio).
 */
type SectionKey = 'portfolio' | 'alerts' | 'watchlist' | 'opportunities';

const EMPTY_RETRY_TOKENS: Record<SectionKey, number> = {
    portfolio: 0,
    alerts: 0,
    watchlist: 0,
    opportunities: 0,
};

/**
 * Estado de carga por sección con el patrón de components/LoadingState.tsx: el
 * texto vive en un nodo `sr-only` y el esqueleto va `aria-hidden`. Antes cada
 * sección escribía su propio `role="status"` con `aria-label` (que no se
 * anuncia) y cuatro variantes distintas de `animate-pulse`.
 */
type StepStatus = 'done' | 'pending' | 'unknown';

type VisitState = { status: 'pending' | 'ok' | 'unavailable'; tickers: string[] };

interface OnboardingStep {
    key: 'watchlist' | 'brief' | 'thesis' | 'position';
    title: string;
    body: string;
    status: StepStatus;
    href: string;
    cta: string;
    sr?: string;
    secondary?: { href: string; label: string };
}

interface OnboardingStepsProps {
    userId: string;
    watchlistCount: number | null;
    watchlistSymbol: string | null;
    holdingCount: number | null;
    holdingSymbols: string[];
    alertCount: number | null;
    /** undefined = cargando; null = lectura fallida/N/D; array = tesis guardadas. */
    thesisTickers: string[] | null | undefined;
    visited: VisitState;
}

/**
 * Escalera de puesta en marcha del inicio. Antes solo se pintaba con la
 * cartera vacía y solo marcaba la watchlist; ahora marca los cuatro pasos con
 * datos que el inicio ya lee (watchlist, posiciones y reglas de alerta) o con
 * una lectura batch pequeña (tesis). El brief se verifica con las fichas
 * abiertas en ESTE navegador: no hay lectura de «visto» en el servidor y no se
 * inventa progreso (si no se puede comprobar, el paso queda sin marcar y lo
 * dice). La «siguiente mejor acción» es el primer paso no completado.
 */
function OnboardingSteps({
    userId,
    watchlistCount,
    watchlistSymbol,
    holdingCount,
    holdingSymbols,
    alertCount,
    thesisTickers,
    visited,
}: OnboardingStepsProps) {
    const t = useT();
    const stepClass = 'flex min-h-[44px] items-start gap-3 rounded-lg border border-gray-700/40 bg-surface-2 p-3';
    const linkClass = 'inline-flex min-h-[44px] shrink-0 items-center text-sm text-teal-300 hover:text-teal-200';
    const secondaryLinkClass = 'inline-flex min-h-[44px] shrink-0 items-center text-xs text-gray-400 underline underline-offset-2 hover:text-teal-200';

    const personalSymbols = new Set<string>();
    const normalizedWatchlistSymbol = watchlistSymbol?.trim().toUpperCase() || null;
    if (normalizedWatchlistSymbol) personalSymbols.add(normalizedWatchlistSymbol);
    for (const symbol of holdingSymbols) {
        const normalized = symbol.trim().toUpperCase();
        if (normalized) personalSymbols.add(normalized);
    }

    const thesisList = thesisTickers ?? [];
    const thesisTicker = thesisList.find((ticker) => personalSymbols.has(ticker.toUpperCase()))
        ?? thesisList[0]
        ?? null;
    const visitedPersonal = visited.tickers.find((ticker) => personalSymbols.has(ticker.toUpperCase()));
    const briefTicker = visitedPersonal
        ?? visited.tickers[0]
        ?? normalizedWatchlistSymbol
        ?? holdingSymbols[0]
        ?? thesisTicker;
    // Sin tesis guardada, el enlace de generación usa la empresa del brief.
    const thesisTarget = thesisTicker ?? briefTicker;

    // 1 · Sigue 2 empresas (watchlist).
    const watchlistMissing = watchlistCount === null ? null : Math.max(0, 2 - watchlistCount);
    const watchlistDone = watchlistCount !== null && watchlistCount >= 2;
    const watchlistUnit = watchlistMissing === 1 ? t('home.steps.company') : t('home.steps.companies');
    const watchlistBody = watchlistCount === null
        ? t('home.steps.followUnknown')
        : watchlistDone
            ? t('home.steps.followDone', {
                count: watchlistCount,
                unit: watchlistCount === 1 ? t('home.steps.company') : t('home.steps.companies'),
            })
            : t('home.steps.followTodo', { missing: watchlistMissing ?? 0, unit: watchlistUnit });

    // 2 · Brief con fuentes (ficha abierta en este navegador).
    const briefDone = visited.status === 'ok' && visited.tickers.length > 0;
    const briefBody = visited.status === 'pending'
        ? t('home.steps.briefChecking')
        : visited.status === 'unavailable'
            ? t('home.steps.briefUnknown')
            : briefDone
                ? t('home.steps.briefDone', { symbol: briefTicker ?? '' })
                : t('home.steps.briefTodo');

    // 3 · Tesis guardada (lectura batch con presupuesto; null = N/D).
    const thesisState = thesisTickers === undefined ? 'loading' : thesisTickers === null ? 'unavailable' : thesisList.length > 0 ? 'done' : 'pending';
    const thesisBody = thesisState === 'loading'
        ? t('home.steps.thesisChecking')
        : thesisState === 'unavailable'
            ? t('home.steps.thesisUnknown')
            : thesisState === 'done'
                ? thesisList.length === 1
                    ? t('home.steps.thesisDoneOne', { symbol: thesisTarget ?? '' })
                    : t('home.steps.thesisDoneOther', { count: thesisList.length, symbol: thesisTarget ?? '' })
                : t('home.steps.thesisTodo');

    // 4 · Posición o alerta (posiciones + reglas de alerta).
    const positionKnown = holdingCount !== null && alertCount !== null;
    const holdingsDone = (holdingCount ?? 0) > 0;
    const alertsDone = (alertCount ?? 0) > 0;
    const holdingUnit = (holdingCount ?? 0) === 1 ? t('home.steps.holding') : t('home.steps.holdings');
    const alertUnit = (alertCount ?? 0) === 1 ? t('home.steps.alert') : t('home.steps.alerts');
    const positionBody = !positionKnown
        ? t('home.steps.positionUnknown')
        : holdingsDone && alertsDone
            ? t('home.steps.positionDoneBoth', {
                holdings: holdingCount ?? 0,
                holdingUnit,
                alerts: alertCount ?? 0,
                alertUnit,
            })
            : holdingsDone
                ? t('home.steps.positionDoneHoldings', { count: holdingCount ?? 0, unit: holdingUnit })
                : alertsDone
                    ? t('home.steps.positionDoneAlerts', { count: alertCount ?? 0, unit: alertUnit })
                    : t('home.steps.positionTodo');

    const steps: OnboardingStep[] = [
        {
            key: 'watchlist',
            title: t('home.steps.followTitle'),
            body: watchlistBody,
            status: watchlistCount === null ? 'unknown' : watchlistDone ? 'done' : 'pending',
            href: watchlistDone ? '/watchlist' : '/watchlist?anadir=1',
            cta: watchlistDone ? t('home.steps.view') : t('home.steps.add'),
            sr: t('home.steps.watchlistSr'),
        },
        {
            key: 'brief',
            title: t('home.steps.briefTitle'),
            body: briefBody,
            status: visited.status === 'pending' || visited.status === 'unavailable' ? 'unknown' : briefDone ? 'done' : 'pending',
            href: briefTicker ? `/research/${encodeURIComponent(briefTicker)}` : '/research',
            cta: briefTicker ? t('home.steps.briefCtaSymbol', { symbol: briefTicker }) : t('home.steps.searchCompany'),
        },
        {
            key: 'thesis',
            title: t('home.steps.thesisTitle'),
            body: thesisBody,
            status: thesisState === 'loading' || thesisState === 'unavailable' ? 'unknown' : thesisState === 'done' ? 'done' : 'pending',
            href: thesisTarget ? `/research/${encodeURIComponent(thesisTarget)}?view=tesis` : '/research',
            cta: thesisState === 'done' ? t('home.steps.thesisOpen') : thesisTarget ? t('home.steps.thesisGenerate') : t('home.steps.searchCompany'),
            sr: thesisTarget ? t('home.steps.thesisSr', { symbol: thesisTarget }) : undefined,
            secondary: { href: '/knowledge', label: t('home.steps.evidence') },
        },
        {
            key: 'position',
            title: t('home.steps.positionTitle'),
            body: positionBody,
            status: !positionKnown ? 'unknown' : holdingsDone || alertsDone ? 'done' : 'pending',
            href: holdingsDone ? '/portfolio' : '/portfolio?anadir=1',
            cta: holdingsDone ? t('home.steps.viewPortfolio') : t('home.steps.positionCta'),
            secondary: { href: '/alerts', label: alertsDone ? t('home.steps.viewAlerts') : t('home.steps.createAlert') },
        },
    ];

    const completed = steps.filter((step) => step.status === 'done').length;
    const next = steps.find((step) => step.status !== 'done') ?? null;

    // Al completar los cuatro pasos la tarjeta se retira sola y no vuelve:
    // el alta ya está hecha. Persistido en ESTE navegador Y POR USUARIO
    // (onboarding-completion); sin storage solo se oculta en la sesión en
    // que se completa. Layout effect: la retirada se aplica ANTES del
    // primer pintado, sin parpadeo de la tarjeta al volver al Inicio.
    const [dismissed, setDismissed] = useState(false);
    const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;
     
    useIsoLayoutEffect(() => {
        try {
            if (isOnboardingComplete(window.localStorage, userId)) {
                setDismissed(true);
                return;
            }
        } catch {
            // Sin acceso a storage: se decide con el estado de la sesión.
        }
        if (completed === 4) {
            try {
                markOnboardingComplete(window.localStorage, userId);
            } catch {
                // Sin acceso a storage: se oculta igualmente en esta sesión.
            }
            setDismissed(true);
        }
    }, [completed, userId]);
     

    if (dismissed) return null;

    return (
        <div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <h3 className="text-base font-semibold text-white">{t('home.steps.title')}</h3>
                <p className="text-xs text-gray-500" aria-live="polite">{t('home.steps.progress', { done: completed })}</p>
            </div>
            <p className="mt-1 text-sm text-gray-400">{t('home.steps.subtitle')}</p>
            {next ? (
                <div className="mt-4 rounded-lg border border-teal-500/30 bg-teal-500/5 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-teal-300">{t('home.steps.next')}</p>
                    <p className="mt-1 text-sm font-medium text-gray-100">{next.title}</p>
                    <p className="mt-1 text-xs text-gray-400">{next.body}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-x-4">
                        <IntentLink href={next.href} className={linkClass} aria-label={next.sr ? `${next.cta}${next.sr}` : undefined}>
                            {next.cta}
                        </IntentLink>
                        {next.secondary ? <IntentLink href={next.secondary.href} className={secondaryLinkClass}>{next.secondary.label}</IntentLink> : null}
                    </div>
                </div>
            ) : (
                <div className="mt-4 rounded-lg border border-teal-500/30 bg-teal-500/5 p-3">
                    <p className="text-sm font-medium text-teal-200">{t('home.steps.allDone')}</p>
                    <p className="mt-1 text-xs text-gray-400">{t('home.steps.allDoneBody')}</p>
                </div>
            )}
            <ol className="mt-4 space-y-2">
                {steps.map((step) => (
                    <li className={stepClass} data-status={step.status} key={step.key}>
                        {step.status === 'done'
                            ? <CheckCircle2 aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-teal-400" />
                            : step.status === 'unknown'
                                ? <CircleDashed aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
                                : <Circle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-gray-500" />}
                        <div className="min-w-0 flex-1">
                            <p className="text-sm font-medium text-gray-100">{step.title}</p>
                            <p className="text-xs text-gray-400">{step.body}</p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                            <IntentLink href={step.href} className={linkClass} aria-label={step.sr ? `${step.cta}${step.sr}` : undefined}>
                                {step.cta}
                            </IntentLink>
                            {step.secondary ? <IntentLink href={step.secondary.href} className={secondaryLinkClass}>{step.secondary.label}</IntentLink> : null}
                        </div>
                    </li>
                ))}
            </ol>
        </div>
    );
}

function SectionSkeleton({ rows = 3, className }: { rows?: number; className?: string }) {
    const t = useT();
    return (
        <div className={className}>
            <span className="sr-only" role="status">{t('common.states.loading')}</span>
            <div aria-hidden="true" className="space-y-3">
                {Array.from({ length: rows }).map((_, index) => (
                    <Skeleton className="h-12 w-full" key={index} />
                ))}
            </div>
        </div>
    );
}



/**
 * Esqueleto de «Tu cartera hoy» con la MISMA estructura que la tarjeta con
 * posiciones (desglose, fila de G/P, nota, rejilla de hasta 4 posiciones y
 * enlace) y las mismas clases de rejilla, para que el hueco reservado crezca
 * igual por breakpoint. Con 5 filas fijas (≈330 px) la tarjeta real medía
 * ≈850 px a 375 px y ≈580 px en escritorio, y empujaba el resto del inicio:
 * CLS 0,16 en móvil (barrido del 29-oct-2026).
 */
function PortfolioCardSkeleton() {
    const t = useT();
    return (
        <div data-testid="portfolio-skeleton">
            <span className="sr-only" role="status">{t('common.states.loading')}</span>
            <div aria-hidden="true" className="space-y-5">
                <div className="surface-card rounded-xl border border-gray-700/50 bg-surface-1 p-4">
                    <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2">
                        {Array.from({ length: 4 }).map((_, index) => (
                            <div key={index}>
                                <Skeleton className="h-5 w-28" />
                                <Skeleton className="mt-1 h-7 w-32" />
                            </div>
                        ))}
                    </div>
                </div>
                <Skeleton className="h-10 w-full sm:h-5" />
                <Skeleton className="h-4 w-2/3" />
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {Array.from({ length: 4 }).map((_, index) => (
                        <Skeleton className="h-14 w-full sm:h-[4.5rem]" key={index} />
                    ))}
                </div>
                <Skeleton className="h-11 w-40" />
            </div>
        </div>
    );
}

/**
 * Error de una sección con su reintento. El reintento se VE (auditoría 8,
 * hallazgo 0): mientras la lectura está en curso el botón lleva spinner y
 * «Reintentando…» y queda deshabilitado; antes, pulsar «Reintentar» con dato
 * en caché no producía ningún cambio visible. El error no es solo texto
 * (auditoría 8, hallazgo 10): lleva además la acción útil de la sección.
 */
function InlineSectionError({ message, onRetry, retrying = false, details }: {
    message: string;
    onRetry: () => void;
    retrying?: boolean;
    details?: { href: string; label: string };
}) {
    const t = useT();
    const text = message.startsWith('ui.sectionError.') ? t(message as Parameters<typeof t>[0]) : message;
    return (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
            <span>{text}</span>
            <button
                type="button"
                onClick={onRetry}
                disabled={retrying}
                aria-busy={retrying || undefined}
                className="inline-flex min-h-11 min-w-11 items-center justify-center underline hover:text-amber-100 disabled:opacity-60 disabled:no-underline"
            >
                {retrying ? <span aria-hidden="true" className="mr-2 h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" /> : null}
                {retrying ? t('home.sections.retrying') : t('common.actions.retry')}
            </button>
            {details ? <IntentLink href={details.href} className="inline-flex min-h-11 items-center underline hover:text-amber-100">{details.label}</IntentLink> : null}
        </div>
    );
}

/** El backend devuelve la severidad en inglés ("high", "critical"): sin
 *  traducirla se colaba copy en inglés en la UI. */
const SEVERITY_KEYS = {
    critical: 'home.severity.critical',
    high: 'home.severity.high',
    medium: 'home.severity.medium',
    low: 'home.severity.low',
    info: 'home.severity.info',
} as const;

/** La cabecera de la alerta lleva la fecha del hecho; si es el mismo día que
 *  la hora de entrega que se ve justo al lado, se omite para no repetirla. El
 *  sufijo exacto lo devuelve card-copy (ya traducido y con el formato del
 *  idioma activo): nada de parsear meses en español con regex. */
function alertHeading(heading: string, dateSuffix: string | null, createdAt: string, locale: string): string {
    if (!dateSuffix || !heading.endsWith(dateSuffix)) return heading;
    const created = new Date(createdAt);
    if (Number.isNaN(created.getTime())) return heading;
    const sameDay = new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Europe/Madrid' }).format(created);
    return dateSuffix.endsWith(sameDay) ? heading.slice(0, -dateSuffix.length) : heading;
}

/** Una regla de alerta en una línea legible: "AAPL: precio por encima de 200". */
function alertRuleLabel(alert: Alert, tr: TranslateFn, locale: Locale): string {
    const labels: Record<Alert['type'], string> = {
        price_above: tr('alerts.types.priceAbove'),
        price_below: tr('alerts.types.priceBelow'),
        price_change: tr('alerts.types.priceChange'),
        news: tr('alerts.types.news'),
        earnings: tr('alerts.types.earnings'),
    };
    if (alert.type === 'news' || alert.type === 'earnings') return `${alert.symbol}: ${labels[alert.type]}`;
    const value = typeof alert.condition.value === 'number'
        ? formatNumberFor(alert.condition.value, { maximumFractionDigits: 2 }, undefined, locale)
        : String(alert.condition.value);
    return `${alert.symbol}: ${labels[alert.type]} ${value}`;
}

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

export default function PersonalizedOverview(props: PersonalizedOverviewProps) {
    return <PersonalizedOverviewForUser key={props.userId} {...props} />;
}

function PersonalizedOverviewForUser({ userId, afterAlerts }: PersonalizedOverviewProps) {
    const t = useT();
    // Cifras y fechas con el formato del idioma elegido (antes siempre es-ES).
    const { formatCompact, formatUserDateTime, formatMarketDate, formatMoney, formatNumber, formatPercent, formatPrice, na: NA } = useFormat();
    const locale = useLocale();
    const [retryTokens, setRetryTokens] = useState<Record<SectionKey, number>>(EMPTY_RETRY_TOKENS);
    /** Reintento manual en curso por sección (auditoría 8, hallazgo 0): el botón
     *  «Reintentar» se ve reintentando (spinner + «Reintentando…») hasta que la
     *  lectura se resuelve. Se apaga en cada efecto al terminar su carga. */
    const [retrying, setRetrying] = useState<Record<SectionKey, boolean>>({
        portfolio: false,
        alerts: false,
        watchlist: false,
        opportunities: false,
    });
    const [portfolioSummary, setPortfolioSummary] = useState<PortfolioSummary | null>(null);
    const lastGoodPortfolio = useRef<{ summary: PortfolioSummary; fetchedAt: string } | null>(null);
    const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
    const [watchlistTotal, setWatchlistTotal] = useState(0);
    const lastGoodWatchlist = useRef<{ preview: HomeWatchlistPreview; fetchedAt: string } | null>(null);
    // ISO del dato cacheado que se está mostrando (null = dato fresco del fetch).
    const [watchlistStaleAt, setWatchlistStaleAt] = useState<string | null>(null);
    const [alerts, setAlerts] = useState<Alert[]>([]);
    // Total de reglas activas: el endpoint del inicio solo manda las 3 que se pintan.
    const [alertsTotal, setAlertsTotal] = useState(0);
    const [triggeredAlerts, setTriggeredAlerts] = useState<TriggeredAlertDelivery[]>([]);
    const [opportunities, setOpportunities] = useState<UndervaluedStock[]>([]);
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
            // En el reintento el aviso viejo se queda visible con su botón en
            // «Reintentando…»: si se borrara al empezar, pulsar Reintentar con
            // caché no produciría ningún cambio visible (auditoría 8, hallazgo 0).
            // El éxito lo borra explícitamente en su rama; el fallo lo sustituye.
            if (retryTokens.portfolio === 0) setPortfolioError(null);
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
                // El éxito borra el aviso viejo (en el reintento el aviso se queda
                // visible con su botón en «Reintentando…» hasta que se resuelve).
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
        };
    }, [userId, retryTokens.portfolio]);

    useEffect(() => {
        let active = true;

        const load = async () => {
            setAlertsLoading(true);
            // Como en cartera: en el reintento el aviso viejo se queda hasta que
            // la lectura se resuelve (el éxito lo borra con setAlertsError(null)
            // al final; el fallo lo sustituye).
            if (retryTokens.alerts === 0) setAlertsError(null);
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
            setRetrying((flags) => ({ ...flags, alerts: false }));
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
            // Primera carga: pinta la última vista previa buena guardada (con marca
            // de «Guardado de …») mientras llega el fetch. Si el servidor cae, la
            // sección sigue enseñando ese dato con su fecha en vez de quedarse
            // vacía (auditoría 8, hallazgo 0): mismo patrón que la cartera, con
            // clave por usuario para que otra cuenta no vea esta watchlist.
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
            // Como en cartera: en el reintento el aviso viejo se queda visible con
            // su botón en «Reintentando…» hasta que la lectura se resuelve (el
            // éxito lo borra explícitamente en su rama; el fallo lo sustituye).
            if (retryTokens.watchlist === 0) setWatchlistError(null);
            const result = retryTokens.watchlist === 0
                ? await fetchHomeSection(`/api/home/watchlist?limit=${WATCHLIST_PREVIEW_LIMIT}`, { unavailable: false, total: 0, items: [] as WatchlistItem[] } as HomeWatchlistPreview)
                : await settle(
                    getHomeWatchlistPreview(WATCHLIST_PREVIEW_LIMIT).then((preview) => {
                        if (preview.unavailable) throw new Error('watchlist unavailable');
                        return preview;
                    }),
                    { unavailable: false, total: 0, items: [] as WatchlistItem[] },
                );
            if (!active) return;
            if (result.error) {
                if (!cachedShown) {
                    setWatchlistTotal(0);
                    setWatchlist([]);
                    setWatchlistError(result.error);
                } else {
                    // Con caché visible el aviso de error va sobre el dato guardado,
                    // que sigue mostrándose con su marca de hora.
                    setWatchlistError(result.error);
                }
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
        };
    }, [userId, retryTokens.watchlist]);

    useEffect(() => {
        let active = true;

        const load = async () => {
            setOpportunitiesLoading(true);
            // Como en cartera: en el reintento el aviso viejo se queda hasta que
            // la lectura se resuelve (el éxito lo borra explícitamente en su rama).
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
                .filter((op): op is UndervaluedStock => op !== null)
                .sort((a, b) => b.upside - a.upside));
            setDcfScope(summarizeDcfProbe(results));
            setOpportunitiesError(null);
            setOpportunitiesLoading(false);
            setRetrying((flags) => ({ ...flags, opportunities: false }));
        };

        void load();
        return () => {
            active = false;
        };
    }, [userId, retryTokens.opportunities]);

    // Derivados memorizados: evita reordenar el estado en cada render
    // (.sort() mutaba el array del estado) y recalcula solo si cambian los datos.
    const sortedHoldings = useMemo(() => {
        if (!portfolioSummary) return [];
        return [...portfolioSummary.holdings]
            .sort((a, b) => {
                const aCost = holdingDisplayMode(a) === 'gain';
                const bCost = holdingDisplayMode(b) === 'gain';
                if (aCost !== bCost) return aCost ? -1 : 1;
                return aCost ? Math.abs(b.gainPercent) - Math.abs(a.gainPercent) : b.value - a.value;
            })
            .slice(0, 4);
    }, [portfolioSummary]);

    // Nivel DCA y valor justo único de las posiciones que se ven en el inicio.
    const holdingSignals = useHoldingSignals(sortedHoldings.map((h) => h.symbol));

    /** Frase "tu cartera en una línea": derivada solo del resumen, nunca
     *  del waterfall de oportunidades (F38). */
    const insight = useMemo(() => buildPortfolioInsight(portfolioSummary), [portfolioSummary]);

    /** Mayor variación absoluta desde la compra, no cambio de hoy ni su causa.
     *  Sin base de coste no hay dato para elegir esta posición. */
    const topMover = useMemo<PortfolioHolding | null>(() => {
        const conCoste = (portfolioSummary?.holdings ?? []).filter((h) => h.cost > 0 && !h.fxMissing && !h.quoteMissing);
        if (!conCoste.length) return null;
        return conCoste.reduce((a, b) => Math.abs(b.gainPercent) > Math.abs(a.gainPercent) ? b : a);
    }, [portfolioSummary]);

    const visibleOpportunities = opportunities.slice(0, OPPORTUNITY_TILE_LIMIT);
    /** Alertas disparadas que se pueden publicar (auditoría 6, hallazgo 8):
     *  una alerta de noticias sin titular verificable ni enlace no se pinta.
     *  Si ninguna disparada es publicable, la tarjeta cae al listado de reglas. */
    const publishableTriggered = triggeredAlerts.filter(alertCardIsPublishable);
    const portfolioIsEmpty = !portfolioLoading && !portfolioError && !(portfolioSummary && portfolioSummary.holdings.length > 0);

    return (
        <div className="space-y-6">
            {/* Encabezado: el h1 es el dato accionable del día, no un saludo. */}
            <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-teal-400">{t('home.overview.kicker')}</p>
                <h1 className="mt-1.5 text-2xl font-bold tracking-tight break-words text-gray-100 sm:text-3xl">{t('home.overview.title')}</h1>
            </div>

            {/* 1 · Cartera hoy. La frase «tu cartera en una línea» vive DENTRO de
                esta tarjeta (antes era una tarjeta suelta con el mismo
                portfolioSummary detrás): leer valor y frase juntos es una decisión,
                no dos. Si la lectura de cartera falla, la tarjeta es la que muestra
                el error y su reintento, porque es la dueña del dato. */}
            <Card>
                <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-gray-700/50">
                    <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                        <Wallet aria-hidden="true" className="h-5 w-5 text-blue-400" />
                        {t('home.portfolio.title')}
                    </CardTitle>
                    {portfolioIsEmpty ? (
                        // Sin posiciones, «Ver detalles» llevaba a una cartera vacía: los
                        // primeros pasos de abajo ya dicen qué hacer. El hueco conserva la
                        // altura de la cabecera (sin salto al terminar de cargar).
                        <span aria-hidden="true" className="min-h-[44px]" />
                    ) : (
                        <IntentLink href="/portfolio" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-blue-400 hover:text-blue-300 text-sm transition-colors">
                            <span className="whitespace-nowrap">{t('home.portfolio.details')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                        </IntentLink>
                    )}
                </CardHeader>
                <CardContent className="pt-4">
                    {!portfolioLoading && portfolioSummary && portfolioError ? <InlineSectionError message={portfolioError} onRetry={() => retrySection('portfolio')} retrying={retrying.portfolio} details={{ href: '/portfolio', label: t('home.portfolio.details') }} /> : null}
                    {!portfolioLoading && portfolioSummary && portfolioStaleAt ? <p className="mb-3 text-xs text-gray-500" role="status">{t('home.portfolio.cachedAt', { time: formatUserDateTime(portfolioStaleAt) })}</p> : null}
                    {portfolioLoading ? (
                        // Misma estructura que la tarjeta con posiciones: el hueco
                        // reservado crece igual por breakpoint (CLS móvil).
                        <PortfolioCardSkeleton />
                    ) : portfolioError && !portfolioSummary ? (
                        <InlineSectionError message={portfolioError} onRetry={() => retrySection('portfolio')} retrying={retrying.portfolio} details={{ href: '/portfolio', label: t('home.portfolio.details') }} />
                    ) : portfolioSummary && portfolioSummary.holdings.length > 0 ? (
                        <div className="space-y-5">
                            <PortfolioValueBreakdown summary={portfolioSummary} />
                            <div className="flex items-center justify-between gap-3 text-sm">
                                <span className="text-gray-400">{t('home.portfolio.gainLoss')}</span>
                                <span className={`font-semibold ${changeToneClass(insight.kind !== 'movement' ? null : portfolioSummary.totalGainPercent)}`}>
                                    {insight.kind !== 'movement' ? naFor(locale) : formatPercent(portfolioSummary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                </span>
                            </div>
                            <p className="text-xs text-gray-400">{t('home.portfolio.weightsNote')}</p>
                            {insight.kind === 'empty' && (
                                <p className="text-xs text-gray-400">{t('home.portfolio.empty')}</p>
                            )}
                            {insight.kind === 'no-cost-basis' && (
                                // Si lo que falta es la cotización (el coste sí está), decir eso:
                                // «no tenemos la base de coste» era falso para esas posiciones.
                                <p className="text-xs text-gray-400">
                                    {portfolioSummary.holdings.every((h) => h.quoteMissing && h.cost > 0)
                                        ? t('home.portfolio.noQuote')
                                        : t('home.portfolio.noCostBasis')}
                                </p>
                            )}
                            {insight.kind === 'no-cost-basis' && !portfolioSummary.holdings.every((h) => h.quoteMissing && h.cost > 0) ? (
                                // Qué dato falta y cómo completarlo (auditoría 6, hallazgo 7):
                                // la base de coste se registra en Cartera; sin ella la G/P
                                // seguirá en N/D aunque las posiciones tengan valor.
                                <p className="mt-1 text-xs">
                                    <IntentLink href="/portfolio?anadir=1" className="inline-flex min-h-[44px] items-center text-teal-300 underline underline-offset-2 hover:text-teal-200">
                                        {t('home.portfolio.noCostBasisAction')}
                                    </IntentLink>
                                </p>
                            ) : null}
                            {insight.kind === 'movement' && insight.partial && (
                                <p className="text-xs text-gray-400">{t('home.portfolio.partial')}</p>
                            )}
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                {sortedHoldings
                                    .map((h) => (
                                        <IntentLink
                                            key={h.symbol}
                                            href={`/research/${h.symbol}`}
                                            className="flex min-h-[44px] flex-wrap items-center justify-between gap-3 p-3 bg-gray-800 rounded-lg hover:bg-gray-700 transition-colors border border-gray-700/30"
                                        >
                                            <span className="flex min-w-0 flex-1 flex-col gap-1">
                                                {/* Simbolo y valor en la MISMA fila que envuelve: antes el
                                                    valor era hermano de una columna flex-1 cuyo minimo lo
                                                    fijaba el chip DCA (~150px); con valores largos la
                                                    columna se encogia y el chip tapaba el importe
                                                    (medido en prod a 390px: ASTS/BN/RKLB). */}
                                                <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                                                    <span className="text-white font-semibold">{h.symbol}</span>
                                                    {holdingDisplayMode(h) === 'gain' ? (
                                                        <span className={`font-mono ${changeToneClass(h.gainPercent)}`}>
                                                            {formatPercent(h.gainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                                        </span>
                                                    ) : holdingDisplayMode(h) === 'value' && isValidCurrencyCode(h.baseCurrency) ? (
                                                        // Sin base de coste no hay rentabilidad (N/D), pero el valor y el peso
                                                        // salen de la cotización y se muestran con su divisa.
                                                        <span className="text-right font-mono text-gray-300">
                                                            {formatMoney(h.value, h.baseCurrency)}
                                                            {portfolioSummary && portfolioSummary.equityValue > 0
                                                                ? `\u00a0\u00b7 ${formatPercent((h.value / portfolioSummary.equityValue) * 100, { fromRatio: false, digits: 1 })}`
                                                                : ''}
                                                        </span>
                                                    ) : (
                                                        <span className="font-mono text-gray-500">{NA}</span>
                                                    )}
                                                </span>
                                                {/* Acciones y precio por acción, siempre del dato que ya
                                                    trae el resumen (auditoría 6, hallazgo 7). Cantidad con
                                                    la misma regla que en Cartera (entera sin decimales,
                                                    fraccionaria con hasta 4); sin cotización, N/D. */}
                                                <span className="text-xs text-gray-400 tabular-nums">
                                                    {t('home.portfolio.holdingDetail', {
                                                        quantity: formatNumber(h.quantity, { maximumFractionDigits: 4 }),
                                                        price: h.currentPrice !== null && isValidCurrencyCode(h.nativeCurrency)
                                                            ? formatPrice(h.currentPrice, h.nativeCurrency)
                                                            : NA,
                                                    })}
                                                </span>
                                                {/* La línea de señales solo se pinta cuando las señales han
                                                    llegado: mientras cargaban, el chip DCA pintaba un «…»
                                                    solo y la línea se veía vacía (auditoría 6, hallazgo 7). */}
                                                {holdingSignals !== null ? (
                                                    <span className="flex flex-wrap items-center gap-1">
                                                        <DcaLevelChip symbol={h.symbol} signals={holdingSignals} />
                                                        <HomeFairValueHint holding={h} signals={holdingSignals} />
                                                    </span>
                                                ) : null}
                                            </span>
                                        </IntentLink>
                                    ))}
                            </div>
                            <IntentLink
                                href={topMover ? `/research/${topMover.symbol}?view=changes` : '/portfolio'}
                                className="inline-flex min-h-[44px] items-center gap-1 text-sm text-teal-300 hover:text-teal-200"
                            >
                                <span className="min-w-0">
                                    {topMover ? t('home.portfolio.reviewMover', { symbol: topMover.symbol }) : t('home.portfolio.reviewAll')}
                                </span>
                                <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                            </IntentLink>
                        </div>
                    ) : (
                        <div className="text-center py-8">
                            <p className="text-sm text-gray-400">{t('home.portfolio.empty')}</p>
                            {/* Misma salida que la tarjeta gemela de watchlist y que /risk:
                                el alta vive en /portfolio (?anadir=1 la abre al llegar), así
                                la primera posición se registra donde la lista se refresca. */}
                            <IntentLink href="/portfolio?anadir=1" className="mt-2 inline-flex min-h-[44px] items-center justify-center rounded-lg border border-blue-400/30 px-4 text-sm text-blue-400 hover:bg-blue-950/30">
                                {t('portfolio.addButton.label')}
                            </IntentLink>
                        </div>
                    )}
                </CardContent>
            </Card>

            {/* Puesta en marcha: visible también con cartera, no solo en el
                estado vacío. Marca solo lo verificable y declara el N/D. */}
            <Card>
                <CardContent className="pt-4">
                    <OnboardingSteps
                        userId={userId}
                        watchlistCount={watchlistLoading || watchlistError ? null : watchlistTotal}
                        watchlistSymbol={watchlist[0]?.symbol ?? null}
                        holdingCount={portfolioLoading ? null : portfolioError && !portfolioSummary ? null : (portfolioSummary?.holdings.length ?? 0)}
                        holdingSymbols={portfolioSummary?.holdings.map((holding) => holding.symbol) ?? []}
                        alertCount={alertsLoading || alertsError ? null : alertsTotal}
                        thesisTickers={thesisTickers}
                        visited={visited}
                    />
                </CardContent>
            </Card>

            <HomeAttention />

            {/* 2 · Alertas: la sección que faltaba en el inicio pese a existir /alerts. */}
            <Card>
                <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-gray-700/50">
                    <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                        <BellRing aria-hidden="true" className="h-5 w-5 text-amber-400" />
                        {t('home.alerts.title')}
                    </CardTitle>
                    <IntentLink href="/alerts" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-amber-400 hover:text-amber-300 text-sm transition-colors">
                        <span className="whitespace-nowrap">{t('home.alerts.manage')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                    </IntentLink>
                </CardHeader>
                <CardContent className="pt-4">
                    {alertsLoading ? (
                        <SectionSkeleton rows={2} />
                    ) : alertsError ? (
                        <InlineSectionError message={alertsError} onRetry={() => retrySection('alerts')} retrying={retrying.alerts} details={{ href: '/alerts', label: t('home.alerts.manage') }} />
                    ) : publishableTriggered.length > 0 ? (
                        <div className="space-y-3">
                            {publishableTriggered.map((item) => {
                                // F300-extensión: la tarjeta entera navega con el patrón
                                // de enlace estirado (el CTA principal lleva
                                // after:absolute after:inset-0 sobre la tarjeta
                                // `relative`); el CTA secundario queda por encima con
                                // relative z-10 y conserva su destino. Sin enlaces
                                // anidados ni roles duplicados.
                                const destination = alertCardDestination(item);
                                const copy = alertCardCopy(item, t, locale);
                                return (
                                <article
                                    className={`min-w-0 rounded-lg border p-3 ${destination ? 'relative border-gray-700/50 bg-surface-2 transition-colors hover:border-teal-700/60 hover:bg-surface-1' : 'border-gray-700/50 bg-surface-2'}`}
                                    key={item.id}
                                >
                                    <div className="flex flex-wrap items-center gap-2">
                                        {(item.severity === 'critical' || item.severity === 'high') && <Badge variant="outline">{t(SEVERITY_KEYS[item.severity as keyof typeof SEVERITY_KEYS] ?? 'home.severity.info')}</Badge>}
                                        <span className="text-xs text-gray-500">{formatUserDateTime(item.createdAt)}</span>
                                    </div>
                                    <p className="mt-2 text-sm break-words font-semibold text-gray-100">{alertHeading(copy.heading, copy.dateSuffix, item.createdAt, locale)}</p>
                                    {/* tracked_news lleva el titular crudo de la fuente: misma
                                        traducción bajo demanda que en /alerts (#1493). */}
                                    {alertSummaryIsSourceHeadline(item) ? (
                                        <ExternalNewsHeadline headline={copy.summary} url={item.sourceUrl} className="mt-1 text-sm break-words text-gray-300" />
                                    ) : (
                                        <p className="mt-1 text-sm break-words text-gray-300">{copy.summary}</p>
                                    )}
                                    {!item.alert_type.includes('news') && <details className="relative z-10 mt-2 break-words text-xs text-gray-400"><summary className="min-h-11 cursor-pointer py-2 text-teal-300 sm:min-h-10">{t('home.alerts.originalNotice')}</summary><p className="whitespace-pre-wrap">{copy.technical}</p></details>}
                                    {(item.ticker || item.sourceUrl) && (
                                        <span className="mt-2 inline-flex flex-wrap gap-3">
                                            {item.ticker && (
                                                <IntentLink
                                                    className="inline-flex min-h-[44px] items-center text-xs text-teal-400 after:absolute after:inset-0 after:rounded-lg after:content-[''] hover:text-teal-300 hover:underline"
                                                    href={alertThesisHref(item.ticker)}
                                                >
                                                    {t('home.alerts.reviewThesis', { symbol: item.ticker })}
                                                </IntentLink>
                                            )}
                                            {item.sourceUrl && (
                                                <a
                                                    className={`inline-flex min-h-[44px] items-center text-xs text-teal-400 hover:text-teal-300 hover:underline ${item.ticker ? 'relative z-10' : "after:absolute after:inset-0 after:rounded-lg after:content-['']"}`}
                                                    href={item.sourceUrl}
                                                    rel="noopener noreferrer"
                                                    target="_blank"
                                                >
                                                    {t('home.alerts.openDocument')}
                                                </a>
                                            )}
                                        </span>
                                    )}
                                </article>
                                );
                            })}
                            <p className="text-xs text-gray-500">
                                {`${alertsTotal === 1 ? t('home.alerts.rulesActiveOne') : t('home.alerts.rulesActiveOther', { n: alertsTotal })} · ${t('home.alerts.evaluated')}`}
                            </p>
                        </div>
                    ) : alertsTotal > 0 ? (
                        <div className="space-y-2">
                            {alerts.slice(0, 3).map((alert) => (
                                <IntentLink
                                    href="/alerts"
                                    className="flex min-h-11 min-w-0 items-center break-words rounded px-1 -mx-1 py-0.5 text-sm text-gray-300 transition-colors hover:text-amber-300"
                                    key={alert._id}
                                >
                                    {alertRuleLabel(alert, t, locale)}
                                </IntentLink>
                            ))}
                            <p className="text-xs text-gray-500">
                                {`${alertsTotal === 1 ? t('home.alerts.rulesActiveOne') : t('home.alerts.rulesActiveOther', { n: alertsTotal })} · ${t('home.alerts.noneTriggered')}`}
                            </p>
                        </div>
                    ) : (
                        <div className="text-center py-6">
                            <p className="text-gray-400 text-sm">{t('common.states.noAlerts')}</p>
                            <p className="text-gray-500 text-sm mt-2">{t('common.states.noAlertsHint')}</p>
                            <IntentLink href="/alerts" className="mt-3 inline-flex min-h-[44px] items-center justify-center rounded-lg border border-teal-400/20 px-5 text-sm text-teal-400 transition-colors hover:text-teal-300">
                                {t('home.alerts.createFirst')}
                            </IntentLink>
                        </div>
                    )}
                </CardContent>
            </Card>

            {afterAlerts}

            {/* 3 · Watchlist: mirada de 3 filas. La lista completa es /watchlist. */}
            <Card>
                <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-gray-700/50">
                    <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                        <Eye aria-hidden="true" className="h-5 w-5 text-yellow-400" />
                        {t('home.watchlist.recent')}
                    </CardTitle>
                    <IntentLink href="/watchlist" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-yellow-400 hover:text-yellow-300 text-sm transition-colors">
                        <span className="whitespace-nowrap">{t('home.watchlist.viewAll')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                    </IntentLink>
                </CardHeader>
                <CardContent className="pt-4">
                    {watchlistLoading ? (
                        <SectionSkeleton rows={3} />
                    ) : watchlistError && watchlist.length === 0 ? (
                        <InlineSectionError message={watchlistError} onRetry={() => retrySection('watchlist')} retrying={retrying.watchlist} details={{ href: '/watchlist', label: t('home.watchlist.viewAll') }} />
                    ) : watchlist.length > 0 ? (
                        <div className="space-y-3">
                            {watchlistError ? <InlineSectionError message={watchlistError} onRetry={() => retrySection('watchlist')} retrying={retrying.watchlist} details={{ href: '/watchlist', label: t('home.watchlist.viewAll') }} /> : null}
                            {watchlistStaleAt ? <p className="text-xs text-gray-500" role="status">{t('home.watchlist.cachedAt', { time: formatUserDateTime(watchlistStaleAt) })}</p> : null}
                            <div className="space-y-1">
                                {watchlist.map((stock) => (
                                    <IntentLink
                                        key={stock.symbol}
                                        href={`/research/${stock.symbol}`}
                                        className="flex min-h-[44px] items-center justify-between gap-2 p-3 bg-surface-2 rounded-lg hover:bg-gray-800/80 transition-colors group"
                                    >
                                        <div className="flex min-w-0 items-center gap-3">
                                            <div className="min-w-0">
                                                <span className="block truncate text-white font-medium group-hover:text-yellow-400 transition-colors">{stock.symbol}</span>
                                                <p className="block truncate text-xs text-gray-500" title={stock.name}>{stock.name}</p>
                                            </div>
                                        </div>
                                        <div className="shrink-0 text-right">
                                            {stock.price != null ? (
                                                <>
                                                    <div className="text-white font-mono">{isValidCurrencyCode(stock.currency) ? formatPrice(stock.price, stock.currency) : formatNumber(stock.price)}</div>
                                                    {stock.priceKind === 'close' && (
                                                        <div className="text-xs text-gray-500">{stock.priceAsOf ? t('home.watchlist.close', { date: formatMarketDate(stock.priceAsOf) }) : t('home.watchlist.closeNoDate')}</div>
                                                    )}
                                                    {stock.changePercent != null && (
                                                        <div className={`text-xs ${changeToneClass(stock.changePercent)}`}>
                                                            {formatPercent(stock.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                                        </div>
                                                    )}
                                                </>
                                            ) : (
                                                <>
                                                    <div className="font-mono text-gray-500" title={t('home.watchlist.noQuote')}>&mdash;</div>
                                                    <div className="text-xs uppercase tracking-wide text-gray-500">{t('home.watchlist.noData')}</div>
                                                </>
                                            )}
                                        </div>
                                    </IntentLink>
                                ))}
                            </div>
                            <p className="text-xs text-gray-500">
                                {watchlistTotal > watchlist.length ? t('home.watchlist.lastNOfTotal', { n: watchlist.length, total: watchlistTotal }) : t('home.watchlist.totalCount', { total: watchlistTotal })} ·{' '}
                                {/* Enlace dentro de un párrafo: subrayado siempre (WCAG 2.2 SC 1.4.1),
                                    no solo distinguible por el color amarillo. */}
                                <IntentLink href="/watchlist" className="inline-flex min-h-[44px] items-center text-yellow-400 underline underline-offset-2">
                                    {t('home.watchlist.seeFullList')}
                                </IntentLink>
                            </p>
                        </div>
                    ) : (
                        <div className="text-center py-8">
                            <p className="text-gray-400 text-sm">{t('home.watchlist.empty')}</p>
                            {/* /watchlist tiene su propio «Añadir empresa» (con alta por
                                símbolo): es el destino directo, sin pasar por /search. */}
                            <IntentLink href="/watchlist" className="mt-2 inline-flex min-h-[44px] items-center justify-center rounded-lg border border-yellow-400/30 px-4 text-sm text-yellow-400 hover:bg-yellow-950/30">
                                {t('home.watchlist.addCompanies')}
                            </IntentLink>
                        </div>
                    )}
                </CardContent>
            </Card>

            {/* 4 · Oportunidades por valor intrínseco. Mientras carga, o sin candidatas y sin error, el bloque no se pinta (así no aparece y desaparece): una tarjeta que solo dice «ninguna» no aporta. */}
            {!opportunitiesLoading && (opportunitiesError || opportunities.length > 0) && (
            <Card>
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-x-2 pb-2 border-b border-gray-700/50">
                    <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                        <Gem aria-hidden="true" className="h-5 w-5 text-purple-400" />
                        {t('home.opportunities.title')}
                    </CardTitle>
                    <IntentLink href="/screener" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-purple-400 hover:text-purple-300 text-sm transition-colors">
                        <span className="whitespace-nowrap">{t('home.opportunities.refine')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                    </IntentLink>
                </CardHeader>
                <CardContent className="pt-4">
                    {opportunitiesLoading ? (
                        <SectionSkeleton rows={2} />
                    ) : opportunitiesError ? (
                        <InlineSectionError message={opportunitiesError} onRetry={() => retrySection('opportunities')} retrying={retrying.opportunities} details={{ href: '/screener', label: t('home.opportunities.refine') }} />
                    ) : opportunities.length > 0 ? (
                        <>
                            <p className="mb-4 text-xs text-gray-500">
                                {dcfScopeNote(
                                    t,
                                    dcfScope ?? { probed: DCF_CANDIDATE_LIMIT, evaluated: DCF_CANDIDATE_LIMIT, failed: 0 },
                                    formatCompact(MIN_MARKET_CAP, { maximumFractionDigits: 0 }),
                                )}
                            </p>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                                {visibleOpportunities.map((op) => {
                                    const priceLabel = isValidCurrencyCode(op.currency) ? t('home.opportunities.price') : t('home.opportunities.priceUnknownCurrency', { na: NA });
                                    return (
                                        <IntentLink key={op.symbol} href={`/research/${op.symbol}?view=valoracion`}>
                                            <div className="surface-card p-4 bg-surface-1 rounded-xl border border-gray-700/30 hover:border-purple-500/50 hover:bg-surface-2 transition-all group">
                                                <div className="flex justify-between items-start mb-2">
                                                    <div>
                                                        <h3 className="font-bold text-white group-hover:text-purple-400 transition-colors">{op.symbol}</h3>
                                                        <p className="text-xs text-gray-400 tabular-nums">
                                                            {priceLabel}: {isValidCurrencyCode(op.currency) ? formatPrice(op.price, op.currency) : formatNumber(op.price)}
                                                        </p>
                                                    </div>
                                                    <Badge className="border-good/30 bg-good/10 text-good tabular-nums">
                                                        {t('home.opportunities.potential', { value: formatPercent(op.upside, { fromRatio: false, digits: 1, signDisplay: 'always' }) })}
                                                    </Badge>
                                                </div>
                                                <div className="w-full bg-gray-800 h-1.5 rounded-full mt-2 overflow-hidden">
                                                    <div
                                                        className="h-full bg-gradient-to-r from-good-strong to-good"
                                                        style={{ width: `${Math.min(op.upside, 100)}%` }}
                                                    />
                                                </div>
                                                <CanonicalFairValueInline
                                                    align="right"
                                                    asOf={op.fairValueAsOf ?? null}
                                                    className="mt-2"
                                                    compact
                                                    currency={op.fairValueCurrency ?? null}
                                                    label={op.fairValueLabel ? t('home.opportunities.source', { label: fairValueLabelText(op.fairValueLabel, locale) }) : null}
                                                    locale={locale}
                                                    publishable={op.publishable ?? !op.orientation}
                                                    source={op.fairValueSource ?? null}
                                                    stale={op.stale ?? false}
                                                    unknownCurrencyText={t('home.opportunities.fairUnknown', { na: NA, value: formatNumber(op.fairValue) })}
                                                    value={op.fairValue}
                                                    warnings={op.fairValueWarnings}
                                                />
                                            </div>
                                        </IntentLink>
                                    );
                                })}
                            </div>
                            {/* Recortar la parrilla no puede callar lo que queda fuera. */}
                            {opportunities.length > OPPORTUNITY_TILE_LIMIT && (
                                <p className="mt-4 text-xs text-gray-500">
                                    {t('home.opportunities.topN', { limit: OPPORTUNITY_TILE_LIMIT, total: opportunities.length })}
                                </p>
                            )}
                        </>
                    ) : null}
                </CardContent>
            </Card>
            )}
        </div>
    );
}
