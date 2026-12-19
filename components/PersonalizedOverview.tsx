'use client';
import { changeToneClass, isValidCurrencyCode } from '@/lib/format';
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import IntentLink from '@/components/layout/IntentLink';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { ArrowDown, ArrowRight, ArrowUp, ArrowUpRight, BellRing, CalendarDays, CheckCircle2, Circle, CircleDashed, Columns2, Eye, RefreshCw, SlidersHorizontal, Wallet } from 'lucide-react';
import { DcaLevelChip, useHoldingSignalsState } from '@/components/portfolio/HoldingSignals';
import { fairValueCoverage, fairValueGapAbsenceReason, fairValueGapPercent } from '@/lib/portfolio/holding-signals';
import { type PortfolioHolding, type PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { type HomeWatchlistItem } from '@/lib/actions/home-overview.actions';
import { type TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { type FollowedEarningsCalendar } from '@/lib/actions/catalysts.actions';
import type { HomeAlertRule } from '@/lib/home/read-section';
import { holdingDisplayMode, valuationHoldLabel } from '@/lib/portfolio/holding-display';
import { netWorthBreakdown, portfolioAsOfDeclaration, portfolioAsOfWithQuality } from '@/lib/portfolio/cartera-canonical';
import { headlineReturnUnavailableText } from '@/lib/portfolio/headline-return-reason';
import PortfolioBeginnerRamp from '@/components/portfolio/PortfolioBeginnerRamp';
import { cashFreshness } from '@/components/portfolio/PortfolioDataNotice';
import { ExperienceLevelLink, useExperienceMode } from '@/components/ui/experience-mode';
import { allocationWeightByHolding, topHoldingsByWeight } from '@/lib/portfolio-allocation';
import { alertCardDestination, alertThesisHref } from '@/lib/alerts/card-destination';
import { researchHref } from '@/lib/research/research-href';
import { alertCardCopy } from '@/lib/alerts/card-copy';
import { alertInboxQueue, displaySeverity, needsHeadlineReview, pendingReviewPublicHeadline, pickTodayTriggeredAlert } from '@/lib/alerts/triggered-groups';
import { pendingReviewCount } from '@/lib/alerts/badge';
import { alertSourceLabel } from '@/lib/alerts/source-label';
import { safeAssistantSourceUrl as safeSourceUrl } from '@/lib/research/assistant-contract';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { buildPortfolioInsight } from '@/lib/portfolio-insight';
import { clearOnboardingComplete, isOnboardingComplete, markOnboardingComplete, ONBOARDING_RESHOW_PARAM, serverOnboardingComplete } from '@/lib/home/onboarding-completion';
import { safeHttpUrl } from '@/lib/safe-http-url';
// Selector de nivel del onboarding: chunk propio, solo se descarga si
// «Primeros pasos» tiene que ofrecer la elección (primer uso).
const ExperienceModeForm = dynamic(() => import('@/components/settings/ExperienceModeForm'), { ssr: false });
import { importBrokerHref } from '@/lib/portfolio/add-dialog-link';
import { useHomeSections, MIN_MARKET_CAP, type VisitState } from '@/lib/home/use-home-sections';
import { companyTickerLabel } from '@/lib/home/company-label';
import HomeAlertRuleLabel from '@/components/home/HomeAlertRuleLabel';
import { InfoTip } from '@/components/ui/info-tip';
import PriceProvenanceLine from '@/components/common/PriceProvenanceLine';
import CanonicalCutoffLine from '@/components/common/CanonicalCutoffLine';
import { priceSessionDate } from '@/lib/market/canonical-cutoff';
import { InlineSectionError, SectionSkeleton } from '@/components/home/home-section-states';
import {
    DEFAULT_HOME_LAYOUT, HOME_VIEWS, homePresetLayout, isDefaultHomeLayout, isHomeBlockHalfWidth, moveHomeBlock,
    parseHomeLayout, serializeHomeLayout, toggleHomeBlock, toggleHomeBlockWidth, visibleHomeBlocks,
    type HomeBlock, type HomeLayout, type HomePresetView,
} from '@/lib/home/home-layout';

// Secciones bajo el pliegue en chunks propios (auditoria-3, hueco P1 nº 10,
// §2.1.2; presupuesto JS por ruta): su JS ya no viaja en la primera carga
// de /inicio. `ssr: false` porque ambas se alimentan de lecturas de cliente
// y su SSR era un esqueleto vacío o nada: HomeAttention difiere su lectura
// un macrotask y las oportunidades solo se pintan tras el sondeo DCF
// (~7 s). El padre solo las monta cuando toca (oportunidades: con error o
// con candidatas), así que el chunk ni siquiera se descarga antes.
const HomeAttention = dynamic(() => import('@/components/HomeAttention'), { ssr: false });
const HomeOpportunitiesSection = dynamic(() => import('@/components/home/HomeOpportunitiesSection'), { ssr: false });

interface PersonalizedOverviewProps {
    userId: string;
    /** Bloque de servidor que se pinta entre Alertas y Watchlist (calendario). */
    afterAlerts?: ReactNode;
    /** Contexto de mercado: tras «Qué ha cambiado», nunca antes (móvil primero). */
    afterToday?: ReactNode;
    /**
     * La MISMA lectura de resultados seguidos que alimenta la tira de días
     * (EarningsDayStrip), lanzada en el servidor sin esperarla, sin una
     * segunda lectura. La fila de «resultados de hoy» del resumen solo
     * entra si la lectura ya había llegado al publicarse la foto
     * sincronizada de primera carga: si llega después no reescribe el
     * titular (la tira de abajo sí la pinta al llegar). null = la lectura
     * falló y la tira ya lo omite; aquí tampoco se inventa fila.
     */
    earningsCalendar?: Promise<FollowedEarningsCalendar | null>;
    /** Inicio configurable guardado en la cuenta (spec); null = por defecto. */
    initialLayout?: string | null;
    /** ¿Ya eligió nivel de detalle (Simple/Intermedio/Experto) en la
     *  cuenta o en este navegador? Si no, «Primeros pasos» le ofrece
     *  elegirlo en el primer uso; si sí, no se le vuelve a preguntar. */
    experienceChosen?: boolean;
    /** Noticias de la cartera: último bloque por defecto, configurable. */
    news?: ReactNode;
}

/** Valor justo único de una posición en el inicio: margen frente al precio y su fuente. */
function HomeFairValueHint({ holding, signals, failed = false }: { holding: PortfolioHolding; signals: ReturnType<typeof useHoldingSignalsState>['signals']; failed?: boolean }) {
    const t = useT();
    const { formatNumber, formatPercent, formatPrice } = useFormat();
    if (signals === null) return null;
    // La lectura de señales falló: no es «sin valor justo», es «no se pudo
    // cargar» (/portfolio sí mostraba el valor
    // justo de UBER y BN con la misma fuente). Sin este estado, Inicio
    // negaba un dato que Cartera sí tenía.
    if (failed) return <span className="text-sm text-gray-500" title={t('portfolio.holdingSignals.signalsUnavailableTitle')}>{t('portfolio.holdingSignals.signalsUnavailable')}</span>;
    const fair = signals.fairValues[holding.symbol.toUpperCase()];
    if (!fair) {
        // Ausencia con motivo del backend, igual que en Cartera: «sin
        // valor justo» a secas no dice si falta tesis, inputs o si la
        // cifra está en cuarentena.
        const absence = signals.fairValueAbsences?.[holding.symbol.toUpperCase()];
        return <span className="text-sm text-gray-500" title={absence?.reason ?? undefined}>{t('home.fair.none')}{absence?.reason ? <span className="block text-xs leading-snug">{absence.reason}</span> : null}</span>;
    }
    const gap = fairValueGapPercent(holding.currentPrice, holding.nativeCurrency, fair);
    // Extremo/no publicable/antiguo: la cifra se enseña etiquetada
    // orientativa también en Inicio; antes una tesis fuera de banda
    // salía como «VJ 1.234 · tesis», sin aviso, y el nowrap empujaba
    // la fila fuera de la pantalla en móvil.
    const indicative = !fair.publishable || Boolean(fair.plausibilityWarning) || Boolean(fair.stale);
    // Sin margen, la cifra lleva su divisa (como en la fila de Cartera) y el
    // título dice por qué falta: un número pelado junto a filas con
    // «VJ +X %» se leía como otro porcentaje o como un hueco.
    const gapAbsence = gap === null ? fairValueGapAbsenceReason(holding.currentPrice, holding.nativeCurrency, fair) : null;
    const fairValueText = fair.currency && isValidCurrencyCode(fair.currency)
        ? formatPrice(fair.value, fair.currency)
        : formatNumber(fair.value);
    return (
        <span className="min-w-0 break-words text-sm text-gray-300 tabular-nums" title={[t('home.fair.title', { label: fair.label }), gapAbsence ? t(({
            indicative: 'portfolio.holdingSignals.noMarginIndicative',
            stale: 'portfolio.holdingSignals.noMarginStale',
            'out-of-band': 'portfolio.holdingSignals.noMarginOutOfBand',
            currency: 'portfolio.holdingSignals.noMarginCurrency',
            'no-price': 'portfolio.holdingSignals.noMarginNoPrice',
        } as const)[gapAbsence]) : null].filter(Boolean).join(' ')}>
            {t('home.fair.abbr')} {gap !== null ? formatPercent(gap, { fromRatio: false, digits: 0, signDisplay: 'always' }) : fairValueText}
            <span className="text-gray-500"> · {indicative ? t('home.fair.indicative') : fair.source === 'tesis' ? t('home.fair.source.tesis') : fair.source === 'motor' ? t('home.fair.source.motor') : t('home.fair.source.orient')}</span>
        </span>
    );
}

/**
 * Estado de carga por sección con el patrón de components/LoadingState.tsx: el
 * texto vive en un nodo `sr-only` y el esqueleto va `aria-hidden`. Antes cada
 * sección escribía su propio `role="status"` con `aria-label` (que no se
 * anuncia) y cuatro variantes distintas de `animate-pulse`.
 */
type StepStatus = 'done' | 'pending' | 'unknown';

interface OnboardingStep {
    key: 'watchlist' | 'brief' | 'thesis' | 'position';
    title: string;
    body: string;
    status: StepStatus;
    href: string;
    cta: string;
    sr?: string;
    secondary?: { href: string; label: string };
    extra?: { href: string; label: string };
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
    /** Lecturas de los pasos aún en vuelo: no se pinta la tarjeta hasta
     *  saber si el alta ya está hecha (si no, a un usuario dado de alta le
     *  parpadea «Primeros pasos» en cada carga hasta que resuelven). */
    readingsPending?: boolean;
    /** Solo cuando alguna lectura de los pasos falló: reintenta solo esas. */
    onRetryFailedReads?: () => void;
    /** Sin elección de nivel de detalle: el selector va primero en la
     *  tarjeta, antes del siguiente paso de la puesta en marcha. */
    experienceChosen?: boolean;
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
    readingsPending = false,
    onRetryFailedReads,
    experienceChosen = true,
}: OnboardingStepsProps) {
    const t = useT();
    const stepClass = 'flex min-h-[44px] items-start gap-3 rounded-lg border border-gray-700/40 bg-surface-2 p-3';
    const linkClass = 'inline-flex min-h-[44px] shrink-0 items-center text-sm text-teal-300 hover:text-teal-200';
    const secondaryLinkClass = 'inline-flex min-h-[44px] shrink-0 items-center text-sm text-gray-400 underline underline-offset-2 hover:text-teal-200';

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

    // 2 · Brief con fuentes (ficha abierta en este navegador). Una tesis
    // guardada también lo prueba: nadie guarda una tesis sin pasar por la
    // ficha, y exigir además la visita en ESTE navegador dejaba a un
    // usuario ya dado de alta con «Primeros pasos» en 3 de 4 en cada
    // navegador o dispositivo nuevo (falso onboarding).
    const briefDone = (visited.status === 'ok' && visited.tickers.length > 0) || thesisList.length > 0;
    const briefBody = briefDone
        ? t('home.steps.briefDone', { symbol: briefTicker ?? '' })
        : visited.status === 'pending'
            ? t('home.steps.briefChecking')
            : visited.status === 'unavailable'
                ? t('home.steps.briefUnknown')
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
            status: briefDone ? 'done' : visited.status === 'pending' || visited.status === 'unavailable' ? 'unknown' : 'pending',
            href: briefTicker ? researchHref(briefTicker) : '/research',
            cta: briefTicker ? t('home.steps.briefCtaSymbol', { symbol: briefTicker }) : t('home.steps.searchCompany'),
        },
        {
            key: 'thesis',
            title: t('home.steps.thesisTitle'),
            body: thesisBody,
            status: thesisState === 'loading' || thesisState === 'unavailable' ? 'unknown' : thesisState === 'done' ? 'done' : 'pending',
            href: thesisTarget ? researchHref(thesisTarget, '?view=tesis') : '/research',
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
            // Quien ya invierte llega a valor en minutos importando el
            // extracto de su bróker: la vía rápida, junto al alta manual.
            extra: holdingsDone ? undefined : { href: importBrokerHref(), label: t('home.steps.importBroker') },
        },
    ];

    const completed = steps.filter((step) => step.status === 'done').length;
    const next = steps.find((step) => step.status !== 'done') ?? null;
    // Alta ya hecha según la cuenta (sin depender de este navegador): con
    // watchlist, tesis y posición/alerta en el servidor, la tarjeta es un
    // falso onboarding aunque aquí no conste ninguna ficha abierta.
    const serverComplete = serverOnboardingComplete({
        watchlistCount,
        holdingCount,
        alertCount,
        thesisCount: thesisTickers === undefined || thesisTickers === null ? null : thesisList.length,
    });

    // Al completar los cuatro pasos la tarjeta se retira sola y no vuelve:
    // el alta ya está hecha. Persistido en ESTE navegador Y POR USUARIO
    // (onboarding-completion); sin storage solo se oculta en la sesión en
    // que se completa. Layout effect: la retirada se aplica ANTES del
    // primer pintado, sin parpadeo de la tarjeta al volver al Inicio.
    const [dismissed, setDismissed] = useState(false);
    // Vuelta atrás desde Ayuda (?primeros-pasos=1): se limpia la marca y la
    // tarjeta se muestra en esta sesión aunque los pasos estén completados;
    // sin esto, el efecto de abajo la retiraría al instante.
    const [reshown, setReshown] = useState(false);
    // Una vez pintada, un reintento de lectura no la esconde: solo se
    // retiene antes de la primera resolución, que es cuando parpadearía.
    const [shownOnce, setShownOnce] = useState(false);
    // Ajuste durante el render (patrón React para estado derivado de props):
    // sin efecto, la marca llega antes del pintado y no hay render en cascada.
    if (!readingsPending && !shownOnce) setShownOnce(true);
    const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

    useIsoLayoutEffect(() => {
        if (reshown) return;
        try {
            const url = new URL(window.location.href);
            if (url.searchParams.get(ONBOARDING_RESHOW_PARAM) === '1') {
                setReshown(true);
                url.searchParams.delete(ONBOARDING_RESHOW_PARAM);
                window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
                try {
                    clearOnboardingComplete(window.localStorage, userId);
                } catch {
                    // Sin acceso a storage: se muestra igualmente en esta sesión.
                }
                setDismissed(false);
                return;
            }
        } catch {
            // URL ilegible: se decide con la marca guardada, como siempre.
        }
        try {
            if (isOnboardingComplete(window.localStorage, userId)) {
                setDismissed(true);
                return;
            }
        } catch {
            // Sin acceso a storage: se decide con el estado de la sesión.
        }
        if (completed === 4 || serverComplete) {
            try {
                markOnboardingComplete(window.localStorage, userId);
            } catch {
                // Sin acceso a storage: se oculta igualmente en esta sesión.
            }
            setDismissed(true);
        }
    }, [completed, reshown, serverComplete, userId]);
     

    if (dismissed) return null;
    // Sin parpadeo de falso onboarding: mientras las lecturas resuelven no
    // se sabe si la tarjeta toca; la vuelta desde Ayuda sí la muestra ya.
    if (readingsPending && !reshown && !shownOnce) return null;

    return (
        <Card>
        <CardContent className="pt-4">
        <div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <h3 className="text-base font-semibold text-white">{t('home.steps.title')}</h3>
                <p className="text-sm text-gray-500" aria-live="polite">{t('home.steps.progress', { done: completed })}</p>
                {/* Descarte manual: misma marca por usuario que al completar
                    los 4 pasos («no volver a mostrar»); se deshace desde
                    Ayuda, junto al enlace del tour. */}
                <button
                    type="button"
                    onClick={() => {
                        try {
                            markOnboardingComplete(window.localStorage, userId);
                        } catch {
                            // Sin acceso a storage: se oculta en esta sesión.
                        }
                        setDismissed(true);
                    }}
                    className="inline-flex min-h-[44px] items-center text-sm text-gray-500 underline underline-offset-2 hover:text-gray-300"
                >
                    {t('home.steps.hide')}
                </button>
            </div>
            {onRetryFailedReads ? (
                // Los «Sin datos» de los pasos no tenían reintento visible
                // Las secciones de abajo sí lo tienen, pero
                // esta tarjeta es lo primero que se lee. Reintenta solo las
                // lecturas que fallaron, no todo el inicio.
                <button type="button" onClick={onRetryFailedReads} className="mt-2 inline-flex min-h-11 min-w-11 items-center justify-center text-sm text-teal-300 underline hover:text-teal-200">{t('common.actions.retry')}</button>
            ) : null}
            {!experienceChosen ? (
                <div className="mt-4 min-w-0 rounded-lg border border-gray-700/60 bg-surface-2 p-3">
                    <ExperienceModeForm initial={null} variant="onboarding" />
                </div>
            ) : null}
            {next ? (
                <div className="mt-4 rounded-lg border border-teal-500/30 bg-teal-500/5 p-3">
                    <p className="text-sm font-semibold text-teal-300">{t('home.steps.next')}</p>
                    <p className="mt-1 text-sm font-medium text-gray-100">{next.title}</p>
                    <p className="mt-1 text-sm text-gray-400">{next.body}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-x-4">
                        <IntentLink href={next.href} className={linkClass} aria-label={next.sr ? `${next.cta}${next.sr}` : undefined}>
                            {next.cta}
                        </IntentLink>
                        {next.secondary ? <IntentLink href={next.secondary.href} className={secondaryLinkClass}>{next.secondary.label}</IntentLink> : null}
                        {next.extra ? <IntentLink href={next.extra.href} className={secondaryLinkClass}>{next.extra.label}</IntentLink> : null}
                    </div>
                </div>
            ) : (
                <div className="mt-4 rounded-lg border border-teal-500/30 bg-teal-500/5 p-3">
                    <p className="text-sm font-medium text-teal-200">{t('home.steps.allDone')}</p>
                    <p className="mt-1 text-sm text-gray-400">{t('home.steps.allDoneBody')}</p>
                </div>
            )}
            {/* Ancho de escritorio (W17): «Primeros pasos» era una sola
                columna de filas de ~100 px con el enlace a la derecha. A
                partir de xl (el inicio ya es max-w-full) los cuatro pasos
                fluyen en 2 columnas reales; en móvil y tablet no cambia
                nada. Solo disposición: el contenido de /inicio no se toca. */}
            <ol className="mt-4 space-y-2 xl:grid xl:grid-cols-2 xl:gap-3 xl:space-y-0">
                {steps.map((step) => (
                    <li className={stepClass} data-status={step.status} key={step.key}>
                        {step.status === 'done'
                            ? <CheckCircle2 aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-teal-400" />
                            : step.status === 'unknown'
                                ? <CircleDashed aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-gray-500" />
                                : <Circle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-gray-500" />}
                        <div className="min-w-0 flex-1">
                            <p className="text-sm font-medium text-gray-100">{step.title}</p>
                            <p className="text-sm text-gray-400">{step.body}</p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                            {/* El paso destacado en «Siguiente mejor acción»
                                ya enlaza a este mismo destino: repetir el
                                enlace aquí duplicaba el CTA en la misma
                                tarjeta («Añade empresas» dos
                                veces, en el cuadro y en la lista). La acción
                                vive en el cuadro de arriba; en la lista queda
                                solo el enlace secundario, si lo hay. */}
                            {step.key === next?.key ? null : (
                                <IntentLink href={step.href} className={linkClass} aria-label={step.sr ? `${step.cta}${step.sr}` : undefined}>
                                    {step.cta}
                                </IntentLink>
                            )}
                            {step.secondary ? <IntentLink href={step.secondary.href} className={secondaryLinkClass}>{step.secondary.label}</IntentLink> : null}
                            {step.extra ? <IntentLink href={step.extra.href} className={secondaryLinkClass}>{step.extra.label}</IntentLink> : null}
                        </div>
                    </li>
                ))}
            </ol>
        </div>
        </CardContent>
        </Card>
    );
}

/**
 * Esqueleto de «Tu cartera hoy» con la MISMA estructura que la tarjeta con
 * posiciones (resumen de total y G/P, nota, rejilla de hasta 4 posiciones
 * y enlace), para que el hueco reservado crezca igual por breakpoint.
 */
function PortfolioCardSkeleton() {
    const t = useT();
    return (
        <div data-testid="portfolio-skeleton">
            <span className="sr-only" role="status">{t('common.states.loading')}</span>
            <div aria-hidden="true" className="space-y-2">
                <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] gap-x-3 gap-y-2">
                    <Skeleton className="h-10 w-full" />
                    <Skeleton className="h-10 w-full" />
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {Array.from({ length: 4 }).map((_, index) => (
                        // En móvil dos filas: cuatro huecos de posición
                        // hacían la tarjeta enorme y vacía mientras carga.
                        <Skeleton className={index >= 2 ? 'hidden h-11 w-full sm:block' : 'h-11 w-full'} key={index} />
                    ))}
                </div>
            </div>
        </div>
    );
}

const homeMadridDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' });

interface TodayRow {
    icon: typeof BellRing;
    tone?: string;
    headline?: string | null;
    label: string;
    text: ReactNode;
    href: string;
    external: boolean;
    extra?: string;
    /** Fecha, alcance y advertencias que dan contexto al dato. */
    note?: string;
    /** false = contexto (pendiente de contrastar o dato que no es de
     *  hoy: cierre de ayer, foto vieja, alerta antigua), nunca
     *  «Decisión de hoy». */
    actionable?: boolean;
}

interface TodayPriorityProps {
    triggeredAlerts: TriggeredAlertDelivery[];
    alerts: HomeAlertRule[];
    alertsLoading: boolean;
    alertsError: string | null;
    alertsStaleAt: string | null;
    watchlist: HomeWatchlistItem[];
    watchlistTotal: number;
    watchlistLoading: boolean;
    watchlistError: string | null;
    watchlistStaleAt: string | null;
    portfolioLoading: boolean;
    portfolioDailyChange: PortfolioSummary['dailyChange'];
    portfolioStaleAt: string | null;
    /** Calendario ya resuelto por el padre al publicar la foto (ver abajo). */
    earningsCalendar?: FollowedEarningsCalendar | null;
    /** «Ahora» del padre: la tarjeta de Alertas elige con el mismo reloj. */
    nowMs: number;
    /** La cola traída es un recorte (hay más por revisar que filas):
     *  el conteo de 24 h se anuncia como «al menos», nunca exacto. */
    alertsQueueTruncated?: boolean;
    /**
     * Secciones que seguían cargando cuando venció el tope de la foto
     * sincronizada: su fila no entra en el titular al llegar tarde (la
     * tarjeta de abajo sí se actualiza). Un reintento manual las libera.
     */
    frozenSections?: { portfolio: boolean; alerts: boolean; watchlist: boolean };
}

/**
 * «Qué ha cambiado hoy» (A19): resumen de un vistazo arriba del inicio con
 * SOLO datos que la página ya carga (sin lecturas nuevas ni TTFB extra):
 * la alerta disparada más reciente con su conteo de 24 h, el mayor
 * movimiento del día entre las últimas añadidas a la watchlist (alcance
 * declarado: la vista previa son 3 filas, no la lista entera) y
 * (A20) la variación de la última foto diaria de cartera, que viaja en
 * el resumen ya leído: si la foto no es de hoy se fecha, nunca se
 * disfraza de hoy, y sin foto comparable no hay fila (la G/P desde la
 * compra sigue solo en su tarjeta). Las filas salen de la foto
 * sincronizada de primera carga (use-home-sections): todas a la vez, con
 * los mismos contadores que las tarjetas de abajo; ninguna fila aparece
 * después reescribiendo el titular ni moviendo la «decisión de hoy». Por
 * eso la oportunidad de más potencial ya no es fila de aquí: su sondeo
 * DCF (~7 s) llegaba siempre tarde y cambiaba el titular a mitad de
 * lectura; vive en su bloque de abajo, dueño del dato. Los resultados
 * de hoy solo entran si su lectura ya estaba en la primera foto. Sin
 * filas, la tarjeta no se pinta. Si una lectura falla sin dato guardado,
 * su fila simplemente no aparece: el error lo cuenta su tarjeta.
 */
function TodayPriority({
    triggeredAlerts,
    alerts,
    alertsLoading,
    alertsError,
    alertsStaleAt,
    watchlist,
    watchlistTotal,
    watchlistLoading,
    watchlistError,
    watchlistStaleAt,
    portfolioDailyChange,
    portfolioLoading,
    portfolioStaleAt,
    earningsCalendar,
    nowMs,
    alertsQueueTruncated = false,
    frozenSections = { portfolio: false, alerts: false, watchlist: false },
}: TodayPriorityProps) {
    const t = useT();
    const locale = useLocale();
    const { formatMarketDate, formatMoney, formatNumber, formatPercent, formatUserDateTime } = useFormat();

    const todayMadrid = homeMadridDay.format(nowMs);

    // Igual para las alertas: con el motor caído la fila muestra la última
    // alerta guardada, con su fecha, en vez de desaparecer (A12).
    const alertsStaleNote = alertsStaleAt ? t('home.alerts.cachedAt', { time: formatUserDateTime(alertsStaleAt) }) : undefined;

    let alertRow: TodayRow | null = null;
    if (!frozenSections.alerts && !alertsLoading && !(alertsError && alerts.length === 0 && triggeredAlerts.length === 0)) {
        // Un aviso con reloj adelantado no fue disparado «en las últimas
        // 24 h». Para avisos antiguos sin triggeredAt, la fecha de alta solo
        // sirve para fechar el aviso, nunca el suceso ni el recuento. La
        // elección vive en pickTodayTriggeredAlert: con avisos de 24 h
        // el titular es uno de los contados (head de la cola restringido
        // a la ventana); sin recientes, el head fechado de la cola.
        const { item, recentCount: inDay } = pickTodayTriggeredAlert(triggeredAlerts, nowMs);
        if (item) {
            // Si el único dato comprobable es un enlace, la primera acción
            // es leer la fuente, no pedir una decisión sobre la tesis.
            const reviewSource = needsHeadlineReview(item) ? safeHttpUrl(item.sourceUrl) : null;
            const destination = reviewSource ? { href: reviewSource, external: true } : alertCardDestination(item);
            const copy = alertCardCopy(item, t, locale);
            const sourceLabel = alertSourceLabel(item);
            const heading = alertHeading(copy.heading, copy.dateSuffix, item.createdAt, locale);
            const noticeAt = [item.triggeredAt, item.createdAt].find(value => value && Date.parse(value) <= nowMs);
            const dateNote = copy.dateSuffix && heading === copy.heading ? null : noticeAt
                ? t('home.changes.alertNoticeAt', { time: formatUserDateTime(noticeAt) })
                : t('home.news.noDate');
            // Severidad pintada, no la guardada: una alta sin titular
            // ya va degradada a media y no pide decisión como alta.
            const shownSeverity = displaySeverity(item, nowMs);
            const urgent = shownSeverity === 'critical' || shownSeverity === 'high';
            const reviewNote = reviewSource
                ? t('researchShared.sourceLabels.evidenceStatus.pendingReview')
                : urgent && !copy.sourceHeadline && !sourceLabel ? t('home.alerts.noHeadline') : null;
            // El rótulo «Decisión de hoy» usa el día civil de Madrid.
            // La elección y el contador siguen usando la ventana móvil de 24 h.
            const triggeredMs = Date.parse(item.triggeredAt ?? '');
            const triggeredToday = Number.isFinite(triggeredMs)
                && triggeredMs <= nowMs
                && homeMadridDay.format(triggeredMs) === todayMadrid;
            alertRow = {
                // Ya triada (reconocida/silenciada/cerrada) es contexto
                // fechado, nunca «Decisión de hoy», aunque el disparo
                // sea de hoy: la bandeja la ordena tras lo abierto.
                actionable: !reviewNote && triggeredToday && !alertsStaleAt
                    && item.status !== 'acknowledged' && item.status !== 'snoozed' && item.status !== 'resolved',
                icon: BellRing,
                label: t('home.alerts.title'),
                // Misma cabecera que la tarjeta: sin repetir la fecha del
                // hecho cuando la nota ya lleva la de entrega.
                text: heading,
                // Resumen diario: la fila enseña los movimientos reales
                // (digest_items), no solo el título con la fecha. Sin
                // digest_items no se rellena con la frase genérica.
                headline: reviewSource
                    ? [pendingReviewPublicHeadline(item), t('alerts.triggered.openEventSource'), sourceLabel].filter(Boolean).join(' · ')
                    : copy.sourceHeadline ?? (item.alert_type === 'daily_digest' && item.digest ? copy.summary : null),
                href: destination?.href ?? '/alerts',
                external: destination?.external ?? false,
                // El titular es uno del conjunto contado (mismo pool de
                // 24 h en pickTodayTriggeredAlert); si la cola traída es
                // un recorte de la bandeja, el conteo es un suelo y se
                // anuncia «al menos», no una cifra exacta de otro
                // conjunto. Sin recorte la cifra es la del conjunto.
                extra: inDay > 0
                    ? t(alertsQueueTruncated ? 'home.changes.alerts24hAtLeast' : 'home.changes.alerts24h', { n: inDay })
                    : undefined,
                // Peso con la misma etiqueta y formato que la bandeja:
                // explica por qué este aviso encabeza a igual severidad
                // y cuadra con el peso sin caja de Cartera.
                note: [reviewNote,
                    item.portfolioWeightPct && item.portfolioWeightPct > 0
                        ? t('alerts.triggered.groupWeight', { weight: formatNumber(item.portfolioWeightPct, { maximumFractionDigits: 1 }) })
                        : null,
                    dateNote, alertsStaleNote].filter(Boolean).join(' · '),
            };
        } else {
            // Sin disparos (o sin reglas) no hay fila: «ninguna alerta» y
            // «crea la primera» son relleno en la decisión del día; la
            // tarjeta de Alertas de abajo ya cuenta ese estado una vez.
            alertRow = null;
        }
    }

    let watchlistRow: TodayRow | null = null;
    if (!frozenSections.watchlist && !watchlistLoading && !(watchlistError && watchlist.length === 0)) {
        const movers = watchlist.filter((item) => item.changePercent != null && item.changePercent !== 0);
        if (movers.length > 0) {
            const mover = movers.reduce((a, b) => Math.abs(b.changePercent ?? 0) > Math.abs(a.changePercent ?? 0) ? b : a);
            const notes = [
                watchlistTotal > watchlist.length
                    ? t(watchlist.length === 1 ? 'home.changes.watchlistScopeOne' : 'home.changes.watchlistScope',
                        { n: watchlist.length, total: watchlistTotal })
                    : null,
                mover.priceKind === 'close' && mover.priceAsOf
                    ? t('home.watchlist.close', { date: formatMarketDate(mover.priceAsOf) })
                    : null,
                watchlistStaleAt ? t('home.watchlist.cachedAt', { time: formatUserDateTime(watchlistStaleAt) }) : null,
            ].filter(Boolean);
            // Cierre de ayer (o sin fecha) es contexto fechado, no la
            // decisión de hoy; en vivo o con el cierre de hoy sí puede
            // encabezar. La caché guardada tampoco decide hoy.
            const moverIsToday = !watchlistStaleAt && (mover.priceKind === 'live'
                || (mover.priceKind === 'close' && mover.priceAsOf === todayMadrid));
            watchlistRow = {
                actionable: moverIsToday,
                icon: Eye,
                tone: changeToneClass(mover.changePercent),
                label: t('home.changes.watchlistMover'),
                text: t(mover.priceKind === 'live' && !watchlistStaleAt
                    ? 'home.changes.watchlistMoverText' : 'home.changes.watchlistMoverSnapshot', {
                    // Nombre (TICKER) solo cuando el dato trae un nombre
                    // sano: el flag nameUnavailable manda (una copia de
                    // caché antigua puede traer nombre y flag discordantes)
                    // y el helper exige string y descarta nombres rotos.
                    symbol: companyTickerLabel(mover.nameUnavailable ? null : mover.name, mover.symbol),
                    value: formatPercent(mover.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' }),
                }),
                href: researchHref(mover.symbol),
                external: false,
                note: notes.length > 0 ? notes.join(' · ') : undefined,
            };
        }
    }

    let portfolioRow: TodayRow | null = null;
    if (!frozenSections.portfolio && !portfolioLoading && portfolioDailyChange) {
        const dc = portfolioDailyChange;
        const isToday = dc.isToday && dc.snapshotDate === todayMadrid;
        const notes = [
            isToday
                ? t('home.changes.portfolioVs', { date: formatMarketDate(dc.previousDate) })
                : t('home.changes.portfolioLastSnapshot', { date: formatMarketDate(dc.snapshotDate), previous: formatMarketDate(dc.previousDate) }),
            dc.pricingCoverage < 1
                ? t('home.changes.portfolioCoverage', { pct: formatPercent(dc.pricingCoverage, { digits: 0 }) })
                : null,
            dc.netExternalFlowBase !== 0 ? t('home.changes.portfolioFlowExcluded') : null,
            portfolioStaleAt ? t('home.portfolio.cachedAt', { time: formatUserDateTime(portfolioStaleAt) }) : null,
        ].filter(Boolean);
        portfolioRow = {
            // La última foto guardada (no de hoy) o una lectura cacheada
            // es contexto: no se disfraza de decisión de hoy.
            actionable: isToday && !portfolioStaleAt,
            icon: Wallet,
            tone: changeToneClass(dc.dailyReturn),
            label: t('home.changes.portfolio'),
            text: t('home.changes.portfolioText', {
                value: formatPercent(dc.dailyReturn, { digits: 2, signDisplay: 'always' }),
                amount: formatMoney(dc.amountBase, dc.baseCurrency, { signDisplay: 'always' }),
            }),
            href: '/portfolio',
            external: false,
            note: notes.join(' · '),
        };
    }

    // Resultados de hoy (A21, cierre de «qué ha cambiado hoy»): la lectura
    // ya la hace la tira de días de abajo y el padre la resuelve UNA vez
    // para la foto sincronizada; aquí llega el calendario ya resuelto.
    // Antes esta tarjeta re-resolvía la promesa al montar (tras el
    // esqueleto) y la fila entraba un tick después del primer pintado
    // —con el thenable de Flight, ticks de más—, reescribiendo el
    // titular que la foto debía fijar. Sin resultados hoy no hay fila:
    // la tira semanal ya cuenta la semana y una fila diaria de
    // «ninguno» sería ruido. Si la lectura falla, el padre pasa null
    // y la fila no aparece (la tira se omite entera, dueña del dato).
    const followedCalendar = earningsCalendar ?? null;
    const earningsToday = followedCalendar?.followed_count
        ? followedCalendar.days.find((day) => day.date === todayMadrid && day.events.length > 0)
        : undefined;

    let earningsRow: TodayRow | null = null;
    if (earningsToday) {
        const events = earningsToday.events;
        // Con un solo evento la fila nombra la empresa («NVIDIA (NVDA)»):
        // es la lectura de quien empieza. Con varios se conservan los
        // tickers: una lista de nombres desborda la fila en móvil. El
        // `company` puede venir crudo del master: el helper descarta los
        // nombres rotos con la guarda compartida.
        const shown = events.length === 1
            ? companyTickerLabel(events[0].company, events[0].ticker)
            : events.slice(0, 3).map((event) => event.ticker).join(' · ');
        const held = events.filter((event) => event.origin === 'cartera').length;
        const watched = events.length - held;
        const sessions = new Set(events.map((event) => event.session));
        const notes = [
            held > 0 ? t('home.changes.earningsHeld', { n: held }) : null,
            watched > 0 ? t('home.changes.earningsWatch', { n: watched }) : null,
            // Franja solo si la fuente la da para TODOS y es la misma: una
            // mezcla o un hueco no se resume como si fuera uniforme.
            sessions.size === 1 && !sessions.has(null)
                ? t(events[0].session === 'pre_market' ? 'calendar.earnings.sessionPreMarket' : 'calendar.earnings.sessionAfterMarket')
                : null,
        ].filter(Boolean);
        earningsRow = {
            icon: CalendarDays,
            label: t('home.changes.earnings'),
            text: events.length > 3 ? `${shown} ${t('home.changes.earningsMore', { n: events.length - 3 })}` : shown,
            href: `/calendar/resultados#d-${earningsToday.date}`,
            external: false,
            note: notes.length > 0 ? notes.join(' · ') : undefined,
        };
    }

    const rows = [alertRow, earningsRow, watchlistRow, portfolioRow].filter((row): row is TodayRow => row !== null);
    if (rows.length === 0) {
        const anyRowPending = (portfolioLoading && !frozenSections.portfolio)
            || (alertsLoading && !frozenSections.alerts)
            || (watchlistLoading && !frozenSections.watchlist);
        if (!anyRowPending) return null;
        return (
            <div role="status" aria-busy="true" className="space-y-3 rounded-xl border border-gray-700/60 p-4">
                <span className="sr-only">{t('common.states.loading')}</span>
                <Skeleton className="h-5 w-32" />
                <Skeleton className="h-6 w-3/4" />
            </div>
        );
    }

    // La decisión es la primera fila accionable DE HOY, no la primera
    // fila a ciegas: un cierre de ayer o una alerta antigua arriba no
    // heredan la etiqueta ni tapan la decisión real de debajo. Sin
    // ninguna fila de hoy no hay etiqueta: solo contexto fechado.
    const decisionIndex = rows.findIndex((row) => row.actionable !== false);
    const linkClass = 'group flex min-h-11 items-center gap-3 rounded-lg px-4 py-2 transition-colors hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-teal-400 sm:px-5';
    return (
        <Card data-testid="today-priority" aria-label={t('home.changes.title')}>
            <ul className="divide-y divide-gray-700/60">
                {rows.map(({ icon: Icon, ...row }, index) => {
                    const isDecision = index === decisionIndex;
                    const content = (
                        <>
                            <span className="grid min-w-0 flex-1 items-baseline gap-x-6 gap-y-1 lg:grid-cols-[14rem_minmax(0,1fr)]">
                                {/* Las píldoras bajan de línea si no caben en la
                                    columna: la etiqueta nunca se parte letra a letra. */}
                                <span className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium text-gray-300">
                                    <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-300" />
                                    <span className="shrink-0 whitespace-nowrap">{row.label}</span>
                                    {isDecision ? <span className="shrink-0 rounded-full border border-teal-500/40 px-2 text-sm font-semibold text-teal-200">{t('home.changes.decision')}</span> : null}
                                    {row.extra ? <span className="shrink-0 rounded-full bg-teal-950 px-2 text-sm tabular-nums text-teal-200">{row.extra}</span> : null}
                                </span>
                                <span className={`min-w-0 font-semibold wrap-anywhere tabular-nums group-hover:underline ${isDecision ? 'text-lg' : 'text-base'} ${row.tone ?? 'text-gray-100'}`}>{row.text}</span>
                                {row.headline ? <span className="text-sm wrap-anywhere text-gray-200 lg:col-start-2">{row.headline}</span> : null}
                                {row.note ? <span className="text-sm wrap-anywhere text-gray-400 lg:col-start-2">{row.note}</span> : null}
                            </span>
                            {row.external
                                ? <ArrowUpRight aria-hidden="true" className="h-5 w-5 shrink-0 text-teal-300" />
                                : <ArrowRight aria-hidden="true" className="h-5 w-5 shrink-0 text-teal-300" />}
                        </>
                    );
                    return (
                        <li key={row.label} data-decision={isDecision || undefined} className={isDecision ? 'bg-teal-500/5' : undefined}>
                            {row.external ? (
                                <a href={row.href} target="_blank" rel="noopener noreferrer" className={isDecision ? `${linkClass} py-3` : linkClass}>{content}</a>
                            ) : (
                                <IntentLink href={row.href} className={isDecision ? `${linkClass} py-3` : linkClass}>{content}</IntentLink>
                            )}
                        </li>
                    );
                })}
            </ul>
        </Card>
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


/**
 * Panel «Personalizar Inicio»: vista preset o ajuste fino (mostrar/ocultar
 * y subir/bajar cada bloque, sin arrastrar: funciona con teclado y en
 * móvil). Cada cambio se aplica al instante y se guarda en la cuenta; si
 * el guardado falla se dice y se puede reintentar, nunca se finge guardado.
 */
function HomeCustomizePanel({ layout, saveState, onApply, onRetry }: {
    layout: HomeLayout;
    saveState: 'idle' | 'saving' | 'saved' | 'error';
    onApply: (next: HomeLayout) => void;
    onRetry: () => void;
}) {
    const t = useT();
    const presetViews = HOME_VIEWS.filter((view): view is HomePresetView => view !== 'personalizada');
    // Claves explícitas (no plantilla): el guard i18n las ve y el tipado
    // impide pedir una clave que no exista en el diccionario.
    const blockName = (block: HomeBlock) => t(({
        today: 'home.customize.blocks.today',
        market: 'home.customize.blocks.market',
        portfolio: 'home.customize.blocks.portfolio',
        onboarding: 'home.customize.blocks.onboarding',
        attention: 'home.customize.blocks.attention',
        alerts: 'home.customize.blocks.alerts',
        calendar: 'home.customize.blocks.calendar',
        watchlist: 'home.customize.blocks.watchlist',
        opportunities: 'home.customize.blocks.opportunities',
        news: 'home.customize.blocks.news',
    } as const)[block]);
    const viewName = (view: HomePresetView) => t(({
        completa: 'home.customize.views.completa',
        cartera: 'home.customize.views.cartera',
        mercado: 'home.customize.views.mercado',
        decisiones: 'home.customize.views.decisiones',
        minima: 'home.customize.views.minima',
    } as const)[view]);
    const moveButtonClass = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-surface-2 hover:text-teal-200 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-gray-400';
    return (
        <Card id="home-customize-panel">
            <CardContent className="pt-4">
                <h2 className="flex items-center gap-1 text-lg font-semibold text-white">{t('home.customize.title')}<InfoTip label={t('home.customize.title')}><p>{t('home.customize.hint')}</p></InfoTip></h2>

                <p className="mt-4 text-base font-medium text-gray-300" id="home-customize-view-label">{t('home.customize.viewLabel')}</p>
                <div className="mt-2 flex flex-wrap gap-2" role="group" aria-labelledby="home-customize-view-label">
                    {presetViews.map((view) => (
                        <button
                            key={view}
                            type="button"
                            aria-pressed={layout.view === view}
                            onClick={() => onApply(homePresetLayout(view))}
                            className={layout.view === view
                                ? 'inline-flex min-h-11 items-center rounded-lg border border-teal-500/60 bg-teal-500/10 px-3 text-base font-medium text-teal-200'
                                : 'inline-flex min-h-11 items-center rounded-lg border border-gray-700/60 px-3 text-base text-gray-300 transition-colors hover:border-teal-700/60 hover:text-teal-200'}
                        >
                            {viewName(view)}
                        </button>
                    ))}
                    {layout.view === 'personalizada' ? (
                        <span aria-current="true" className="inline-flex min-h-11 items-center rounded-lg border border-teal-500/60 bg-teal-500/10 px-3 text-base font-medium text-teal-200">
                            {t('home.customize.views.personalizada')}
                        </span>
                    ) : null}
                </div>

                <p className="mt-4 text-base font-medium text-gray-300" id="home-customize-blocks-label">{t('home.customize.blocksLabel')}</p>
                <ul className="mt-2 divide-y divide-gray-700/40" aria-labelledby="home-customize-blocks-label">
                    {layout.order.map((block, index) => {
                        const visible = !layout.hidden.includes(block);
                        const name = blockName(block);
                        return (
                            <li key={block} className="flex items-center gap-1 py-1">
                                <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-3 text-base text-gray-200">
                                    <input
                                        type="checkbox"
                                        checked={visible}
                                        aria-label={t('home.customize.showBlock', { block: name })}
                                        onChange={() => onApply(toggleHomeBlock(layout, block))}
                                        className="h-5 w-5 shrink-0 accent-teal-400"
                                    />
                                    <span className={visible ? 'min-w-0 wrap-anywhere' : 'min-w-0 wrap-anywhere text-gray-500'}>{name}</span>
                                </label>
                                <button
                                    type="button"
                                    aria-label={t(isHomeBlockHalfWidth(layout, block) ? 'home.customize.fullWidth' : 'home.customize.halfWidth', { block: name })}
                                    aria-pressed={isHomeBlockHalfWidth(layout, block)}
                                    disabled={!visible}
                                    onClick={() => onApply(toggleHomeBlockWidth(layout, block))}
                                    className={isHomeBlockHalfWidth(layout, block)
                                        ? 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg bg-teal-400/10 text-teal-300 transition-colors disabled:cursor-not-allowed disabled:opacity-30'
                                        : moveButtonClass}
                                >
                                    <Columns2 aria-hidden="true" className="h-4 w-4" />
                                </button>
                                <button
                                    type="button"
                                    aria-label={t('home.customize.moveUp', { block: name })}
                                    disabled={index === 0}
                                    onClick={() => onApply(moveHomeBlock(layout, block, -1))}
                                    className={moveButtonClass}
                                >
                                    <ArrowUp aria-hidden="true" className="h-4 w-4" />
                                </button>
                                <button
                                    type="button"
                                    aria-label={t('home.customize.moveDown', { block: name })}
                                    disabled={index === layout.order.length - 1}
                                    onClick={() => onApply(moveHomeBlock(layout, block, 1))}
                                    className={moveButtonClass}
                                >
                                    <ArrowDown aria-hidden="true" className="h-4 w-4" />
                                </button>
                            </li>
                        );
                    })}
                </ul>

                <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
                    <button
                        type="button"
                        onClick={() => onApply(DEFAULT_HOME_LAYOUT)}
                        className="inline-flex min-h-11 items-center text-base text-gray-400 underline underline-offset-2 hover:text-teal-200"
                    >
                        {t('home.customize.reset')}
                    </button>
                    <p className="text-base text-gray-500" aria-live="polite">
                        {saveState === 'saving' ? t('home.customize.saving')
                            : saveState === 'saved' ? t('home.customize.saved')
                                : saveState === 'error' ? t('home.customize.saveError')
                                    : null}
                    </p>
                    {saveState === 'error' ? (
                        <button
                            type="button"
                            onClick={onRetry}
                            className="inline-flex min-h-11 items-center text-base text-teal-300 underline underline-offset-2 hover:text-teal-200"
                        >
                            {t('home.customize.retry')}
                        </button>
                    ) : null}
                </div>
            </CardContent>
        </Card>
    );
}

export default function PersonalizedOverview(props: PersonalizedOverviewProps) {
    return <PersonalizedOverviewForUser key={props.userId} {...props} />;
}

function PersonalizedOverviewForUser({ userId, afterAlerts, afterToday, earningsCalendar, initialLayout, experienceChosen, news }: PersonalizedOverviewProps) {
    const t = useT();
    // Densidad real por nivel en Inicio (mismo dato, distinta densidad):
    // Simple ve total, ganancia y resumen llano sin desglose neto ni
    // chips DCA/valor justo; Intermedio suma el desglose; Experto suma
    // la cobertura de valor justo y no ve el «En llano» de la rampa.
    const experienceMode = useExperienceMode();
    const isSimple = experienceMode === 'principiante';
    // Cifras y fechas con el formato del idioma elegido (antes siempre es-ES).
    const { formatDate, formatUserDateTime, formatMarketDate, formatMoney, formatNumber, formatPercent, formatPrice } = useFormat();
    // Primera página sin N/D: hueco discreto, detalle en Cartera.
    const NA = '—';
    const locale = useLocale();
    // Inicio configurable: vista, orden y bloques visibles, guardados en
    // la cuenta (lib/home/home-layout). Sin preferencia, el orden de
    // siempre; el panel solo aparece al pedirlo («Personalizar»).
    const [layout, setLayout] = useState<HomeLayout>(
        () => parseHomeLayout(initialLayout) ?? DEFAULT_HOME_LAYOUT,
    );
    const [customizing, setCustomizing] = useState(false);
    const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
    const saveSeq = useRef(0);
    const saveQueue = useRef(Promise.resolve());

    const applyLayout = (next: HomeLayout) => {
        setLayout(next);
        const spec = serializeHomeLayout(next);
        const seq = ++saveSeq.current;
        setSaveState('saving');
        // Import dinámico: la acción de servidor no viaja en el primer
        // pintado de Inicio; solo se pide cuando el usuario personaliza.
        // Solo una escritura en vuelo. Si se reordena varias veces, guardar
        // únicamente la última edición pendiente después de la anterior.
        saveQueue.current = saveQueue.current.then(async () => {
            if (seq !== saveSeq.current) return;
            try {
                const { updateHomeLayout } = await import('@/lib/actions/home-layout.actions');
                const result = await updateHomeLayout(spec);
                if (saveSeq.current === seq) setSaveState(result.ok ? 'saved' : 'error');
            } catch {
                if (saveSeq.current === seq) setSaveState('error');
            }
        });
    };

    // Solo se piden las lecturas que consume algún bloque visible: con la
    // vista guardada en «cartera» no se leía la tesis (bloque oculto) y con
    // «solo cartera» se lanzaban las cinco. «Qué ha cambiado» consume
    // cartera, alertas y watchlist; «Primeros pasos», cartera,
    // alertas, watchlist y tesis. Sin preferencia guardada (layout por
    // defecto) se pide todo: si la cuenta está a cero, la vista se expande a
    // todos los bloques y cada lectura tiene consumidor.
    const visibleBlocks = visibleHomeBlocks(layout);
    const expandsWhenEmpty = isDefaultHomeLayout(layout);
    const consumedBy = (...blocks: HomeBlock[]) => expandsWhenEmpty || blocks.some((block) => visibleBlocks.includes(block));
    const sectionsEnabled = {
        portfolio: consumedBy('today', 'portfolio', 'onboarding'),
        alerts: consumedBy('today', 'alerts', 'onboarding'),
        watchlist: consumedBy('today', 'watchlist', 'onboarding'),
        opportunities: consumedBy('opportunities'),
        thesis: consumedBy('onboarding'),
    };

    // Lecturas y estado de página unificados en un solo hook
    // (lib/home/use-home-sections.ts): el componente solo pinta.
    const {
        portfolio: { summary: portfolioSummary, loading: portfolioLoading, error: portfolioError, staleAt: portfolioStaleAt },
        alerts: { rules: alerts, total: alertsTotal, triggered: triggeredAlerts, channels: alertChannels, openCount: alertOpenCount, loading: alertsLoading, error: alertsError, staleAt: alertsStaleAt },
        watchlist: { items: watchlist, total: watchlistTotal, loading: watchlistLoading, error: watchlistError, staleAt: watchlistStaleAt },
        opportunities: { items: opportunities, dcfScope, loading: opportunitiesLoading, error: opportunitiesError },
        thesisTickers,
        firstLoadSettled,
        visited,
        retrySection,
        retrying,
    } = useHomeSections(userId, sectionsEnabled);

    // Foto sincronizada de primera carga: hasta que las lecturas primarias
    // se publican de una vez (firstLoadSettled) se pinta UN solo esqueleto
    // y ningún bloque: ni datos parciales, ni contadores de una foto con
    // el titular de otra, ni secciones apareciendo una a una. El paso
    // «brief» de Primeros pasos lee localStorage al montar; también forma
    // parte de la foto para que su contador no cambie tras el primer
    // pintado. Los resultados de hoy solo entran en el titular si su
    // lectura ya había llegado al publicarse la foto (latch de abajo).
    const earningsArrived = useRef<{
        source: NonNullable<typeof earningsCalendar>;
        calendar: FollowedEarningsCalendar | null;
    } | null>(null);
    useEffect(() => {
        earningsArrived.current = null;
        if (!earningsCalendar) return;
        let alive = true;
        // OJO (P0 A22): earningsCalendar llega del servidor como thenable
        // de Flight (ReactPromise), cuyo then() NO devuelve una promesa:
        // encadenar .then(...).catch(...) lanzaba TypeError en cada carga
        // y el ErrorBoundary dejaba /inicio caído. Promise.resolve lo
        // asimila a una promesa nativa antes de encadenar. Se guarda el
        // VALOR, no solo que llegó: el latch de abajo lo entrega a la
        // columna de prioridad ya resuelto, para que la fila pinte en el
        // mismo commit que el resto de la foto y no un tick después.
        Promise.resolve(earningsCalendar).then((calendar) => {
            if (alive) earningsArrived.current = { source: earningsCalendar, calendar };
        }).catch(() => { /* sin fila: la tira ya omite el bloque */ });
        return () => { alive = false; };
    }, [earningsCalendar]);
    const [todayEarningsInSnapshot, setTodayEarningsInSnapshot] = useState<{
        calendar: FollowedEarningsCalendar | null;
    } | null>(null);
    /* eslint-disable react-hooks/set-state-in-effect -- latches de la foto: se fijan una sola vez al publicarse, sin fuente externa suscribible. */
    useEffect(() => {
        if (firstLoadSettled && todayEarningsInSnapshot === null) {
            const arrived = earningsArrived.current;
            setTodayEarningsInSnapshot({
                calendar: arrived && arrived.source === earningsCalendar ? arrived.calendar : null,
            });
        }
    }, [firstLoadSettled, todayEarningsInSnapshot, earningsCalendar]);
    const snapshotReady = firstLoadSettled
        && todayEarningsInSnapshot !== null
        && (!sectionsEnabled.thesis || visited.status !== 'pending');

    // Secciones que seguían cargando al vencer el tope de sincronización:
    // quedan fuera del titular aunque lleguen después (su tarjeta sí se
    // actualiza); un reintento manual las libera porque entonces el
    // cambio lo pide el usuario, no la red.
    const [frozenTodaySections, setFrozenTodaySections] = useState<{
        portfolio: boolean; alerts: boolean; watchlist: boolean;
    } | null>(null);
    useEffect(() => {
        if (snapshotReady && frozenTodaySections === null) {
            setFrozenTodaySections({
                portfolio: portfolioLoading,
                alerts: alertsLoading,
                watchlist: watchlistLoading,
            });
        }
    }, [snapshotReady, frozenTodaySections, portfolioLoading, alertsLoading, watchlistLoading]);
    useEffect(() => {
        if (!frozenTodaySections) return;
        const released = {
            portfolio: frozenTodaySections.portfolio && !retrying.portfolio,
            alerts: frozenTodaySections.alerts && !retrying.alerts,
            watchlist: frozenTodaySections.watchlist && !retrying.watchlist,
        };
        if (released.portfolio !== frozenTodaySections.portfolio
            || released.alerts !== frozenTodaySections.alerts
            || released.watchlist !== frozenTodaySections.watchlist) {
            setFrozenTodaySections(released);
        }
    }, [frozenTodaySections, retrying]);
    /* eslint-enable react-hooks/set-state-in-effect */

    // Reintento de «Primeros pasos»: solo las lecturas que fallaron. La
    // cartera con dato cacheado visible no cuenta: su propio error ya
    // lleva reintento en su tarjeta y el paso no dice «Sin datos».
    const stepsFailedReads = (portfolioError !== null && !portfolioSummary)
        || alertsError !== null || watchlistError !== null || thesisTickers === null;
    const retryFailedSteps = () => {
        if (portfolioError && !portfolioSummary) retrySection('portfolio');
        if (alertsError) retrySection('alerts');
        if (watchlistError) retrySection('watchlist');
        if (thesisTickers === null) retrySection('thesis');
    };


    // Derivados memorizados: evita reordenar el estado en cada render
    // (.sort() mutaba el array del estado) y recalcula solo si cambian los datos.
    const sortedHoldings = useMemo(() => {
        if (!portfolioSummary) return [];
        // Orden por peso, el mismo del reparto de Cartera y de la
        // prioridad de la bandeja: las posiciones que mueven la
        // cartera primero, con su peso pintado en cada fila y el
        // criterio declarado en el alcance del recorte. Antes mandaba
        // |G/P %| sin decirlo: una posición pequeña muy ganadora
        // encabezaba sobre la mayor y el orden no cuadraba con
        // ninguna otra pantalla. Sin peso canónico (suspensión, sin
        // valor) la fila va tras las valoradas (A21).
        return topHoldingsByWeight(portfolioSummary.holdings, 4);
    }, [portfolioSummary]);

    // Peso por fila con el MISMO subconjunto y denominador que Cartera
    // (donut y tabla): posiciones abiertas con valor conocido sobre el
    // bruto Σ|posición|, vía allocationWeightByHolding. Antes Inicio
    // dividía por equityValue del backend (A21), incluía filas cerradas
    // con valor rancio que Cartera excluye y mapeaba por símbolo, así
    // que la misma empresa en dos carteras pintaba el peso de una fila
    // en las dos: Inicio y Cartera daban cifras distintas.
    const holdingWeights = useMemo(
        () => allocationWeightByHolding(portfolioSummary?.holdings ?? []),
        [portfolioSummary],
    );

    // Nivel DCA y valor justo único de las posiciones que se ven en el inicio.
    const holdingSignals = useHoldingSignalsState((portfolioSummary?.holdings ?? []).map((h) => h.symbol));
    // Cobertura con el denominador de Cartera (símbolos únicos sin caja):
    // pedir solo las 4 visibles leía «3 de 4» frente al «1 de 7» de Cartera.
    const fairCoverage = holdingSignals.signals && portfolioSummary
        ? fairValueCoverage(portfolioSummary.holdings, holdingSignals.signals.fairValues)
        : null;

    /** Frase "tu cartera en una línea": derivada solo del resumen, nunca
     *  del waterfall de oportunidades (F38). */
    const insight = useMemo(() => buildPortfolioInsight(portfolioSummary), [portfolioSummary]);
    // El importe de una operación puede coincidir con el coste, pero no
    // es necesariamente el coste medio (p. ej., una venta parcial).
    // Contamos la cartera completa, no solo el recorte de cuatro filas.
    const unquotedCount = portfolioSummary?.holdings.filter((h) => h.quoteMissing && !h.valuationHold).length ?? 0;
    const allUnquoted = unquotedCount > 0 && unquotedCount === portfolioSummary?.holdings.length;
    const showCostAction = insight.kind === 'no-cost-basis'
        && portfolioSummary?.holdings.some((h) => !h.valuationHold && !h.costReviewMessage && (h.cost === null || h.cost <= 0));
    const costReview = portfolioSummary?.holdings.some((h) => Boolean(h.costReviewMessage)) ?? false;
    const gainHelp = insight.kind === 'empty' ? t('home.portfolio.empty')
        : showCostAction ? t('home.portfolio.noCostBasis')
        // Guion por coste IBKR en revisión: sin esto Inicio pintaba «—»
        // mudo y Cartera sí explicaba el motivo en la misma cartera.
        : insight.kind === 'no-cost-basis' && costReview ? t('portfolio.summary.costReviewNotice')
        : insight.kind === 'movement' && insight.partial ? t('home.portfolio.partial')
        : insight.kind === 'no-cost-basis' && unquotedCount > 0 ? t('home.portfolio.gainExcludedEstimate')
        : null;
    // Desglose y fecha canónicos, los mismos que Cartera (misma cifra,
    // misma explicación): bruto + caja − deuda = neto y una sola
    // declaración de foto caja/posiciones, con el respaldo de quality
    // compartido (portfolioAsOfWithQuality, IAW-04).
    const breakdown = portfolioSummary ? netWorthBreakdown(portfolioSummary) : null;
    const asOf = portfolioSummary
        ? portfolioAsOfWithQuality(portfolioSummary, portfolioSummary.quality ? cashFreshness(portfolioSummary.quality) : null)
        : null;

    /** Mayor variación absoluta desde la compra, no cambio de hoy ni su causa.
     *  Sin base de coste no hay dato para elegir esta posición. */
    const topMover = useMemo<PortfolioHolding | null>(() => {
        const conCoste = (portfolioSummary?.holdings ?? []).filter((h) => holdingDisplayMode(h) === 'gain');
        if (!conCoste.length) return null;
        return conCoste.reduce((a, b) => Math.abs(b.gainPercent ?? 0) > Math.abs(a.gainPercent ?? 0) ? b : a);
    }, [portfolioSummary]);
    const estimatedMover = topMover?.quoteMissing && topMover.pnlBasis === 'last_sell';

    function holdingDetail(h: PortfolioHolding) {
        const hasPrice = !h.valuationHold && h.currentPrice !== null && isValidCurrencyCode(h.nativeCurrency);
        const lastTrade = h.quoteMissing && hasPrice;
        const key = !lastTrade ? 'home.portfolio.holdingDetail'
            : h.pnlBasis === 'last_sell' ? 'home.portfolio.holdingLastSale'
            : 'home.portfolio.holdingLastTrade';
        const caption = t(key, {
            quantity: formatNumber(h.quantity, { maximumFractionDigits: 4 }),
            price: hasPrice ? formatPrice(h.currentPrice, h.nativeCurrency) : NA,
        });
        // Sesión del precio por acción, como en Cartera: Inicio mezcla
        // posiciones de mercados distintos y la fecha de la foto del total
        // no fecha cada precio.
        if (lastTrade && h.markDate) return `${caption} · ${formatMarketDate(h.markDate)}`;
        return hasPrice
            ? `${caption} · ${h.asOf ? t('researchShared.sessionDate', { date: formatMarketDate(h.asOf) }) : t('portfolio.holdings.priceUndated')}`
            : caption;
    }

    // Reloj compartido por «Qué ha cambiado» y la tarjeta de Alertas:
    // una sola cola con un solo reloj, para que el titular, el orden y
    // los caps por edad coincidan con la bandeja.
    const [homeNow, setHomeNow] = useState(() => Date.now());
    useEffect(() => {
        let timer: number | undefined;
        function tick() {
            window.clearTimeout(timer);
            const now = Date.now();
            setHomeNow(now);
            // Alineado al minuto: coincide con medianoche en Madrid, también
            // cuando la pestaña se montó a mitad de minuto.
            timer = window.setTimeout(tick, 60_000 - (now % 60_000));
        }
        tick();
        window.addEventListener('focus', tick);
        document.addEventListener('visibilitychange', tick);
        return () => {
            window.clearTimeout(timer);
            window.removeEventListener('focus', tick);
            document.removeEventListener('visibilitychange', tick);
        };
    }, []);
    /** Cola de alertas de Inicio = cola de la bandeja (alertInboxQueue):
     *  mismo criterio, mismo orden y mismo head que /alerts, titulares
     *  incluidos. Sin filtro de publicabilidad: una noticia sin titular
     *  verificable ni enlace que encabeza la bandeja también aparece
     *  aquí, pendiente de revisión, en vez de desaparecer y dejar otra
     *  cola; solo sin disparadas la tarjeta cae al listado de reglas.
     *  También cuando la fuente es la muestra de reserva o una copia
     *  guardada: Inicio no reordena a otro criterio. Las copias locales
     *  antiguas no pasaron necesariamente por el lector HTTP actual:
     *  nunca usar un enlace no navegable como salida principal. */
    const queueTriggered = alertInboxQueue(triggeredAlerts
        .map((item) => ({ ...item, sourceUrl: safeSourceUrl(item.sourceUrl) })), homeNow);

    // Sin posiciones pero con caja/deuda el total existe y Cartera lo
    // muestra: Inicio no puede decir «vacía» y esconder esa cifra.
    const portfolioHasValue = Boolean(portfolioSummary
        && (portfolioSummary.holdings.length > 0
            || portfolioSummary.totalValue !== 0
            || portfolioSummary.cash !== 0));
    const portfolioIsEmpty = !portfolioLoading && !portfolioError && !portfolioHasValue;

    // Usuario nuevo con todo a cero (sin posiciones, ni watchlist, ni
    // alertas, y con las tres lecturas ya resueltas sin error): «Primeros
    // pasos» es lo primero que debe ver, antes que la tarjeta de cartera
    // vacía. Con cualquier dato —o mientras carga o si una lectura falla,
    // cuando el cero no está verificado— se mantiene el orden de siempre.
    const allZero = !portfolioLoading && !portfolioError && portfolioSummary !== null
        && portfolioSummary.holdings.length === 0
        && !watchlistLoading && !watchlistError && watchlistTotal === 0
        && !alertsLoading && !alertsError && alertsTotal === 0
        && triggeredAlerts.length === 0 && alertOpenCount?.open === 0;

    // 1 · Cartera hoy. La frase «tu cartera en una línea» vive DENTRO de
    // esta tarjeta (antes era una tarjeta suelta con el mismo
    // portfolioSummary detrás): leer valor y frase juntos es una decisión,
    // no dos. Si la lectura de cartera falla, la tarjeta es la que muestra
    // el error y su reintento, porque es la dueña del dato.
    const portfolioCard = (
        <Card>
            <CardHeader className="flex flex-row flex-wrap items-center gap-x-3 gap-y-1 space-y-0 border-b border-gray-700/50 pb-2">
                <CardTitle as="h2" className="flex min-w-0 flex-[1_1_max-content] items-center gap-2 text-lg text-gray-100">
                    <Wallet aria-hidden="true" className="h-5 w-5 shrink-0 text-blue-400" />
                    {t('home.portfolio.title')}
                </CardTitle>
                {portfolioIsEmpty ? (
                    // Sin posiciones, «Ver detalles» llevaba a una cartera vacía: los
                    // primeros pasos de abajo ya dicen qué hacer. El hueco conserva la
                    // altura de la cabecera (sin salto al terminar de cargar).
                    <span aria-hidden="true" className="min-h-[44px]" />
                ) : (
                    <span className="ml-auto flex items-center gap-1">
                        <button
                            type="button"
                            onClick={() => retrySection('portfolio')}
                            disabled={retrying.portfolio || portfolioLoading}
                            aria-busy={retrying.portfolio || undefined}
                            aria-label={retrying.portfolio ? t('home.portfolio.refreshing') : t('home.portfolio.refresh')}
                            title={t('home.portfolio.refresh')}
                            data-testid="home-portfolio-refresh"
                            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg px-2 text-gray-300 transition-colors hover:bg-gray-800 hover:text-gray-100 disabled:opacity-60"
                        >
                            <RefreshCw aria-hidden="true" className={`h-4 w-4 ${retrying.portfolio ? 'animate-spin' : ''}`} />
                            <span className="sr-only">{t('home.portfolio.refresh')}</span>
                        </button>
                        <IntentLink href="/portfolio" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-blue-400 hover:text-blue-300 text-sm transition-colors">
                            <span className="whitespace-nowrap">{t('home.portfolio.details')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                        </IntentLink>
                    </span>
                )}
            </CardHeader>
            <CardContent className="pt-3">
                {!portfolioLoading && portfolioSummary && portfolioError ? <InlineSectionError message={portfolioError} onRetry={() => retrySection('portfolio')} retrying={retrying.portfolio} details={{ href: '/portfolio', label: t('home.portfolio.details') }} /> : null}
                {!portfolioLoading && portfolioSummary && portfolioStaleAt ? <p className="mb-3 text-sm text-gray-500" role="status">{t('home.portfolio.cachedAt', { time: formatUserDateTime(portfolioStaleAt) })}</p> : null}
                {portfolioLoading ? (
                    // Misma estructura que la tarjeta con posiciones: el hueco
                    // reservado crece igual por breakpoint (CLS móvil).
                    <PortfolioCardSkeleton />
                ) : portfolioError && !portfolioSummary ? (
                    <InlineSectionError message={portfolioError} onRetry={() => retrySection('portfolio')} retrying={retrying.portfolio} details={{ href: '/portfolio', label: t('home.portfolio.details') }} />
                ) : portfolioSummary && portfolioHasValue ? (
                    <div className="space-y-2" data-testid="home-portfolio-compact">
                        {/* Inicio es resumen: total y G/P, con la MISMA
                            explicación del neto que Cartera (bruto + caja
                            − deuda) en una línea: sin ella, un efectivo
                            negativo bajaba el total sin decir por qué y
                            la cifra no cuadraba con las posiciones. */}
                        {/* Por ancho de la tarjeta y tamaño de letra: una fila por cifra
                            cuando ya no caben dos columnas legibles. */}
                        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] items-start gap-x-3 gap-y-2">
                            <span className="min-w-0">
                                <span className="block text-sm text-gray-400">{t('portfolio.summary.totalValue')}{portfolioSummary.status === 'incomplete_fx' ? t('portfolio.breakdown.partialSuffix') : ''}</span>
                                <span data-private-amount className="block wrap-anywhere text-xl font-bold tabular-nums text-gray-50 sm:text-2xl">{formatMoney(portfolioSummary.totalValue, portfolioSummary.baseCurrency)}</span>
                            </span>
                            {/* Rentabilidad titular MWRR/XIRR, la misma cifra
                                que Cartera; debajo, la ganancia sobre el
                                coste etiquetada como tal. Sin XIRR calculable
                                va «—» CON el motivo del tearsheet en una línea
                                compacta (la misma que Cartera): un guion mudo
                                se leía como dato roto. Nunca se sustituye por
                                ganancia/coste. */}
                            <span className="min-w-0 text-right">
                                <span className="flex items-center justify-end gap-1 text-sm text-gray-400">
                                    {t('portfolio.summary.headlineReturnTitle')}
                                    <InfoTip label={t('portfolio.summary.headlineReturnTitle')}>
                                        <p>{t('portfolio.summary.headlineReturnHelp')}{gainHelp ? ` ${gainHelp}` : ''}</p>
                                    </InfoTip>
                                </span>
                                <span data-testid="home-headline-return" className={`block wrap-anywhere text-lg font-bold tabular-nums ${changeToneClass(portfolioSummary.headlineReturn?.xirr ?? null)}`}>
                                    {portfolioSummary.headlineReturn?.xirr == null
                                        ? '—'
                                        : formatPercent(portfolioSummary.headlineReturn.xirr, { fromRatio: true, digits: 2, signDisplay: 'always' })}
                                </span>
                            </span>
                        </div>
                        {/* Periodo y ganancia sobre coste a ancho
                            completo bajo los valores: dentro de la
                            columna derecha (media tarjeta en 360-390
                            px) la explicacion larga envolvia en
                            muchas lineas y el valor total, alineado
                            abajo, dejaba un hueco enorme a la
                            izquierda. Valor primero; la explicacion
                            del metodo ya vive tras la (i). */}
                        {portfolioSummary.headlineReturn?.xirr == null
                            || (portfolioSummary.headlineReturn?.startDate && portfolioSummary.headlineReturn?.endDate)
                            || insight.kind === 'movement' ? (
                            <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-gray-500" data-testid="home-headline-return-detail">
                                {portfolioSummary.headlineReturn?.xirr == null ? (
                                    <span className="break-words" data-testid="home-headline-return-unavailable">
                                        {headlineReturnUnavailableText(t, portfolioSummary.headlineReturn?.reason, portfolioSummary.headlineReturn?.days)}
                                    </span>
                                ) : null}
                                {portfolioSummary.headlineReturn?.xirr != null
                                    && portfolioSummary.headlineReturn.startDate
                                    && portfolioSummary.headlineReturn.endDate ? (
                                    <span className="break-words" data-testid="home-headline-return-period">
                                        {t('portfolio.summary.headlineReturnPeriod', {
                                            start: formatDate(portfolioSummary.headlineReturn.startDate),
                                            end: formatDate(portfolioSummary.headlineReturn.endDate),
                                            days: portfolioSummary.headlineReturn.days ?? '',
                                        })}
                                    </span>
                                ) : null}
                                {insight.kind === 'movement' ? (
                                    <span data-private-amount className="break-words" data-testid="home-gain-on-cost">
                                        {t('portfolio.summary.gainOnCostLine', {
                                            amount: formatMoney(insight.totalGain, portfolioSummary.baseCurrency),
                                            pct: formatPercent(insight.totalPercent, { fromRatio: false, digits: 2, signDisplay: 'always' }),
                                        })}
                                    </span>
                                ) : null}
                            </p>
                        ) : null}
                        {unquotedCount > 0 ? (
                            <p className="text-sm text-gray-300" data-testid="home-portfolio-no-quote">
                                {allUnquoted
                                    ? t('home.portfolio.noQuote')
                                    : t('home.portfolio.partialQuotes', { missing: unquotedCount, total: portfolioSummary.holdings.length })}
                            </p>
                        ) : null}
                        {/* Desglose del neto, fecha de la foto e instante de
                            cálculo en UN párrafo: eran varias líneas para
                            la misma cifra (captura 2026-12-14). La fecha
                            es la de caja/posiciones (única declaración,
                            mezcla o ausencia incluidas); valuedAt es solo
                            cuándo se calculó, no la fecha de la foto. */}
                        {/* Simple oculta el desglose por densidad, pero con
                            deuda de margen la ecuación es la explicación
                            de por qué el neto es menor que las posiciones
                            (ASTS >100 % del neto): se enseña igual. */}
                        {portfolioSummary && breakdown && asOf ? (
                            <p className="-mt-1 min-w-0 break-words text-sm text-gray-500">
                                {(!isSimple || breakdown.hasDebt) ? (
                                <span className="block" data-testid="portfolio-net-worth-breakdown">
                                    {breakdown.hasDebt
                                        ? t('portfolio.summary.netWorthWithDebt', {
                                            equity: formatMoney(breakdown.equityValue, portfolioSummary.baseCurrency),
                                            cash: formatMoney(breakdown.cashAssets, portfolioSummary.baseCurrency),
                                            debt: formatMoney(breakdown.marginDebt, portfolioSummary.baseCurrency),
                                        })
                                        : t('portfolio.summary.netWorth', {
                                            equity: formatMoney(breakdown.equityValue, portfolioSummary.baseCurrency),
                                            cash: formatMoney(breakdown.cashNet, portfolioSummary.baseCurrency),
                                        })}
                                </span>
                                ) : null}
                                <span className="block" data-testid="portfolio-cash-positions-as-of">
                                    {(() => { const declaration = portfolioAsOfDeclaration(asOf); return t(declaration.key, Object.fromEntries(Object.entries(declaration.dates).map(([name, date]) => [name, formatDate(date)]))); })()}
                                    {portfolioSummary.valuedAt ? (
                                        <span data-testid="portfolio-valued-at">{' · '}{t('portfolio.summary.valuedAt', { time: formatUserDateTime(portfolioSummary.valuedAt) })}</span>
                                    ) : null}
                                </span>
                            </p>
                        ) : null}
                        {portfolioSummary.status === 'incomplete_fx' ? (
                            <p className="text-sm text-gray-400">{t(portfolioSummary.missingFx.length === 1 ? 'portfolio.fxMissingNotice.one' : 'portfolio.fxMissingNotice.other', { n: portfolioSummary.missingFx.length })}</p>
                        ) : null}
                        {holdingSignals.signals !== null && holdingSignals.dcaFailed && holdingSignals.fairValuesFailed ? (
                            <p className="text-sm text-gray-500" title={t('portfolio.holdingSignals.signalsUnavailableTitle')}>{t('portfolio.holdingSignals.signalsUnavailable')}</p>
                        ) : null}
                        {sortedHoldings.length > 0 ? (
                            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" data-testid="home-holding-grid">
                                {sortedHoldings.map((h, holdingIndex) => (
                                    <IntentLink
                                        // La misma empresa en dos carteras son dos
                                        // filas con su peso: el símbolo solo
                                        // repetía la key y React reutilizaba
                                        // la fila de la otra.
                                        key={`${h.symbol}-${holdingIndex}`}
                                        href={researchHref(h.symbol)}
                                        className="flex min-h-[44px] flex-wrap items-center gap-x-2 gap-y-0.5 px-3 py-1.5 bg-gray-800 rounded-lg hover:bg-gray-700 transition-colors border border-gray-700/30"
                                    >
                                        <span className="flex min-w-0 flex-1 flex-col">
                                            {/* Simbolo y valor en la MISMA fila que envuelve: antes el
                                                valor era hermano de una columna flex-1 cuyo minimo lo
                                                fijaba el chip DCA (~150px); con valores largos la
                                                columna se encogia y el chip tapaba el importe
                                                (medido en prod a 390px: ASTS/BN/RKLB). */}
                                            <span className="flex flex-wrap items-center justify-between gap-x-3 leading-5">
                                                <span className="text-white font-semibold">{h.symbol}</span>
                                                {holdingDisplayMode(h) === 'gain' ? (
                                                    <span className="flex max-w-full min-w-0 flex-wrap justify-end gap-x-1 text-right">
                                                        <span className={`font-mono ${changeToneClass(h.gainPercent)}`}>
                                                            {h.quoteMissing && h.pnlBasis === 'last_sell' ? <span className="font-sans text-sm">{t('home.portfolio.estimatedGain')}{' '}</span> : null}
                                                            {formatPercent(h.gainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                                        </span>
                                                        {/* El peso también con G/P: es el criterio
                                                            del orden y solo salía sin base de
                                                            coste, así que el recorte por peso
                                                            no se podía leer en la fila. */}
                                                        {holdingWeights.has(h) ? (
                                                            <span className="min-w-0 max-w-full text-sm text-gray-300">
                                                                {'\u00b7\u00a0'}{t('home.portfolio.weightExcludingCash', {
                                                                    weight: formatPercent(holdingWeights.get(h), { fromRatio: false, digits: 1 }),
                                                                })}
                                                            </span>
                                                        ) : null}
                                                    </span>
                                                ) : holdingDisplayMode(h) === 'value' && isValidCurrencyCode(h.baseCurrency) ? (
                                                    // Sin base de coste no hay rentabilidad (N/D), pero el valor y el peso
                                                    // salen de la cotización y se muestran con su divisa.
                                                    <span className="flex max-w-full min-w-0 flex-wrap justify-end gap-x-1 text-right text-gray-300">
                                                        <span className="whitespace-nowrap font-mono">{formatMoney(h.value, h.baseCurrency)}</span>
                                                        {holdingWeights.has(h) ? (
                                                            <span className="min-w-0 max-w-full font-sans text-sm">
                                                                {'\u00b7\u00a0'}{t('home.portfolio.weightExcludingCash', {
                                                                    weight: formatPercent(holdingWeights.get(h), { fromRatio: false, digits: 1 }),
                                                                })}
                                                            </span>
                                                        ) : null}
                                                    </span>
                                                ) : h.valuationHold ? (
                                                    // Misma etiqueta que Cartera: nunca el valor guardado.
                                                    <span className="text-right text-sm text-gray-400">{valuationHoldLabel(h.valuationHold, locale)}</span>
                                                ) : (
                                                    <span className="font-mono text-gray-500">{NA}</span>
                                                )}
                                            </span>
                                            {/* Sin cotización se conserva el importe del resumen,
                                                pero no se presenta la marca como un precio actual. */}
                                            <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm leading-5 text-gray-400 tabular-nums">
                                                <span>{holdingDetail(h)}</span>
                                                {/* Las señales solo se pintan cuando han llegado:
                                                    mientras cargaban, el chip DCA pintaba un «…»
                                                    solo y la línea se veía vacía. */}
                                                {!isSimple && holdingSignals.signals !== null && !(holdingSignals.dcaFailed && holdingSignals.fairValuesFailed) ? (
                                                    <>
                                                        <DcaLevelChip symbol={h.symbol} signals={holdingSignals.signals} failed={holdingSignals.dcaFailed} />
                                                        <HomeFairValueHint holding={h} signals={holdingSignals.signals} failed={holdingSignals.fairValuesFailed} />
                                                    </>
                                                ) : null}
                                            </span>
                                        </span>
                                    </IntentLink>
                                ))}
                            </div>
                        ) : null}
                        {/* Alcance del recorte: Inicio pinta 4 posiciones; sin el
                            denominador, el valor justo de las visibles se leía
                            como «3 de 4» de toda la cartera (7 en Cartera). */}
                        {sortedHoldings.length > 0 && portfolioSummary.holdings.length > sortedHoldings.length ? (
                            <p className="text-sm text-gray-400">
                                {t('home.portfolio.shownScope', { n: sortedHoldings.length, total: portfolioSummary.holdings.length })}
                            </p>
                        ) : null}
                        {experienceMode === 'avanzado' && fairCoverage && fairCoverage.total > 0 && !holdingSignals.fairValuesFailed ? (
                            <p className="break-words text-sm text-gray-500" data-testid="home-fair-value-coverage">
                                {t('portfolio.holdings.fairValueCoverage', { withFair: fairCoverage.withFairValue, total: fairCoverage.total })}
                                {fairCoverage.indicative.length > 0
                                    ? t('portfolio.holdings.fairValueCoverageIndicative', { n: fairCoverage.indicative.length })
                                    : ''}
                            </p>
                        ) : null}
                        <PortfolioBeginnerRamp />
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                        {showCostAction ? (
                            // Qué dato falta y cómo completarlo, en la fila de
                            // acciones: sin base de coste la G/P seguirá en guion.
                            <IntentLink href="/portfolio?anadir=1" className="inline-flex min-h-[44px] items-center text-sm text-teal-300 underline underline-offset-2 hover:text-teal-200">
                                {t('home.portfolio.noCostBasisAction')}
                            </IntentLink>
                        ) : null}
                        <IntentLink
                            href={topMover ? researchHref(topMover.symbol, '?view=changes') : '/portfolio'}
                            className="inline-flex min-h-[44px] w-fit min-w-0 max-w-full items-center gap-1 text-sm text-teal-300 hover:text-teal-200"
                        >
                            <span className="min-w-0">
                                {topMover
                                    ? t(estimatedMover ? 'home.portfolio.reviewEstimate' : 'home.portfolio.reviewMover', { symbol: topMover.symbol })
                                    : t('home.portfolio.reviewAll')}
                            </span>
                            {topMover?.gainPercent != null && !estimatedMover ? (
                                <span className="shrink-0 tabular-nums">{formatPercent(topMover.gainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}</span>
                            ) : null}
                            <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                        </IntentLink>
                        </div>
                    </div>
                ) : (
                    <div className="text-center py-4">
                        <p className="text-sm text-gray-400">{t('home.portfolio.empty')}</p>
                        {/* Misma salida que la tarjeta gemela de watchlist y que /risk:
                            el alta vive en /portfolio (?anadir=1 la abre al llegar), así
                            la primera posición se registra donde la lista se refresca. */}
                        <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
                            <IntentLink href="/portfolio?anadir=1" className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-blue-400/30 px-4 text-sm text-blue-400 hover:bg-blue-950/30">
                                {t('portfolio.addButton.label')}
                            </IntentLink>
                            {/* La vía rápida de quien ya tiene cartera en su
                                bróker: ?importar=1 abre el importador al llegar. */}
                            <IntentLink href={importBrokerHref()} className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-blue-400/30 px-4 text-sm text-blue-400 hover:bg-blue-950/30">
                                {t('home.steps.importBroker')}
                            </IntentLink>
                        </div>
                    </div>
                )}
            </CardContent>
        </Card>
);

    // Puesta en marcha: visible también con cartera, no solo en el
    // estado vacío. Marca solo lo verificable y declara el N/D.
    const onboardingCard = (
        <OnboardingSteps
            userId={userId}
            watchlistCount={watchlistLoading || watchlistError ? null : watchlistTotal}
            watchlistSymbol={watchlist[0]?.symbol ?? null}
            holdingCount={portfolioLoading ? null : portfolioError && !portfolioSummary ? null : (portfolioSummary?.holdings.length ?? 0)}
            holdingSymbols={portfolioSummary?.holdings.map((holding) => holding.symbol) ?? []}
            alertCount={alertsLoading || alertsError ? null : alertsTotal}
            thesisTickers={thesisTickers}
            visited={visited}
            readingsPending={portfolioLoading || watchlistLoading || alertsLoading || thesisTickers === undefined}
            onRetryFailedReads={stepsFailedReads ? retryFailedSteps : undefined}
            experienceChosen={experienceChosen}
        />
    );

    // Usuario nuevo con todo a cero y sin personalizar: «Primeros pasos»
    // sigue yendo antes que la cartera vacía, como hasta ahora. En cuanto
    // el usuario elige vista u orden, manda su elección.
    const effectiveLayout: HomeLayout = allZero && isDefaultHomeLayout(layout)
        ? { ...layout, hidden: layout.hidden.filter((block) => block !== 'onboarding'), order: ['today', 'market', 'onboarding', 'portfolio', 'attention', 'alerts', 'calendar', 'watchlist', 'opportunities', 'news'] }
        : layout;

    // Tres primeras filas de la cola de la bandeja: la primera tarjeta
    // es el head de /alerts. El titular de «Qué ha cambiado» sale del
    // conjunto de 24 h cuando lo hay (pickTodayTriggeredAlert), así que
    // puede ser otra fila de esta misma cola, nunca una ajena a ella.
    const cardTriggered = queueTriggered.slice(0, 3);
    // Reglas idénticas heredadas (misma identidad que pliega /alerts): en
    // la mirada de Inicio ocupaban dos de las tres filas con el mismo texto.
    const cardRules = [...new Map(alerts.map((alert) => [
        [alert.symbol, alert.type, alert.name ?? '', String(alert.condition.operator ?? ''), String(alert.condition.value ?? '')].join('|'),
        alert,
    ])).values()].slice(0, 3);

    // Hoy: haz esto — una sola columna de prioridad arriba, de la foto
    // sincronizada. El resto de las tarjetas queda debajo, sin tocar su
    // contenido.
    const todayBlock = (
        <TodayPriority
        triggeredAlerts={queueTriggered}
        alerts={alerts}
        alertsLoading={alertsLoading}
        alertsError={alertsError}
        alertsStaleAt={alertsStaleAt}
        watchlist={watchlist}
        watchlistTotal={watchlistTotal}
        watchlistLoading={watchlistLoading}
        watchlistError={watchlistError}
        watchlistStaleAt={watchlistStaleAt}
        portfolioDailyChange={portfolioSummary?.dailyChange ?? null}
        portfolioLoading={portfolioLoading}
        portfolioStaleAt={portfolioStaleAt}
        earningsCalendar={todayEarningsInSnapshot?.calendar ?? undefined}
        nowMs={homeNow}
        alertsQueueTruncated={alertOpenCount
            ? alertOpenCount.critical + alertOpenCount.high > triggeredAlerts.length
            : triggeredAlerts.length >= 15}
        frozenSections={frozenTodaySections ?? undefined}
    />
    );

    // Canales externos activos, en una línea. Sin canal activo no se
    // anuncia nada: el aviso «solo en la app / no activado» era ruido
    // repetido en Inicio (decisión del dueño, 15-dic-2026).
    const activeChannelLabels = alertChannels ? [
        t('alerts.deliveryLabels.channel.inApp'),
        ...(alertChannels.telegram.state === 'on' ? [t('alerts.deliveryLabels.channel.telegram')] : []),
        ...(alertChannels.email.state === 'on' ? [t('alerts.deliveryLabels.channel.email')] : []),
        ...(alertChannels.push.state === 'on' ? [t('alerts.deliveryLabels.channel.push')] : []),
    ] : [];
    const alertsChannelsNotice = !alertsLoading && alertChannels?.hasActiveOutbound
        && (alertsTotal > 0 || queueTriggered.length > 0) ? (
        <p className="mb-3 text-sm text-gray-400" data-testid="home-alerts-channels">
            {t('alerts.channels.label')}: {activeChannelLabels.join(' · ')}
        </p>
    ) : null;

    // Conteo canónico compartido con campana/bandeja en el pie: la
    // muestra de 3 disparadas no es el total. Sin conteo leído se conserva el
    // texto que declara el alcance de la muestra, nunca un cero.
    // Solo con hechos abiertos: «0 hechos abiertos» bajo tarjetas ya
    // cerradas/reconocidas se leía como «sin avisos» contra la propia
    // muestra, y es ruido cuando la bandeja está a cero verificado.
    // Concordancia por cifra: con un solo hecho salía «1 hechos
    // abiertos · 1 requieren acción hoy». Cada mitad elige su
    // singular/plural, como rulesActiveOne/Other justo debajo.
    // Misma cifra y misma etiqueta que la campana y la bandeja:
    // «por revisar» = crítica+alta del conteo canónico compartido
    // (pendingReviewCount). Sin conteo leído no se numera nada.
    const alertsPendingReview = alertOpenCount ? pendingReviewCount(alertOpenCount) : 0;
    const alertsBacklogNote = alertOpenCount && alertOpenCount.open > 0
        ? `${t(alertOpenCount.open === 1 ? 'home.alerts.backlogOpenOne' : 'home.alerts.backlogOpenOther', {
            open: formatNumber(alertOpenCount.open),
        })} · ${alertsPendingReview > 0
            ? t(alertsPendingReview === 1 ? 'home.alerts.backlogActionOne' : 'home.alerts.backlogActionOther', {
                action: formatNumber(alertsPendingReview),
            })
            : t(alertOpenCount.open === 1 ? 'home.alerts.backlogNoActionOne' : 'home.alerts.backlogNoActionOther')}`
        : null;

    // 2 · Alertas: la sección que faltaba en el inicio pese a existir /alerts.
    const alertsCard = (
    <Card>
        <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-gray-700/50">
            <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                <BellRing aria-hidden="true" className="h-5 w-5 text-teal-300" />
                {t('home.alerts.title')}
            </CardTitle>
            <IntentLink href="/alerts" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-teal-300 hover:text-teal-200 text-sm transition-colors">
                <span className="whitespace-nowrap">{t('home.alerts.manage')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
            </IntentLink>
        </CardHeader>
        <CardContent className="pt-3">
            {/* Con dato guardado el error va SOBRE la lista (como en
                cartera y watchlist), no en lugar de ella; sin nada
                guardado el error es la sección entera (A12). */}
            {!alertsLoading && alertsError && (alerts.length > 0 || queueTriggered.length > 0) ? (
                <InlineSectionError message={alertsError} onRetry={() => retrySection('alerts')} retrying={retrying.alerts} details={{ href: '/alerts', label: t('home.alerts.manage') }} />
            ) : null}
            {!alertsLoading && alertsStaleAt ? <p className="mb-3 text-sm text-gray-500" role="status">{t('home.alerts.cachedAt', { time: formatUserDateTime(alertsStaleAt) })}</p> : null}
            {alertsChannelsNotice}
            {alertsLoading ? (
                <SectionSkeleton rows={2} />
            ) : alertsError && alerts.length === 0 && queueTriggered.length === 0 ? (
                <InlineSectionError message={alertsError} onRetry={() => retrySection('alerts')} retrying={retrying.alerts} details={{ href: '/alerts', label: t('home.alerts.manage') }} />
            ) : cardTriggered.length > 0 ? (
                <div className="space-y-3">
                    {cardTriggered.map((item) => {
                        // F300-extensión: la tarjeta entera navega con el patrón
                        // de enlace estirado (el CTA principal lleva
                        // after:absolute after:inset-0 sobre la tarjeta
                        // `relative`); el CTA secundario queda por encima con
                        // relative z-10 y conserva su destino. Sin enlaces
                        // anidados ni roles duplicados.
                        const destination = alertCardDestination(item);
                        const copy = alertCardCopy(item, t, locale);
                        const sourceLabel = alertSourceLabel(item);
                        const pending = needsHeadlineReview(item);
                        const severity = displaySeverity(item, homeNow);
                        const sourceFirst = pending || !item.ticker;
                        const primary = "after:absolute after:inset-0 after:rounded-lg after:content-['']";
                        const secondary = 'relative z-10';
                        const sourceHref = safeHttpUrl(item.sourceUrl);
                        const sourceLink = sourceHref && (
                            <a
                                className={`inline-flex min-h-[44px] min-w-0 items-center gap-1 text-sm wrap-anywhere text-teal-400 hover:text-teal-300 hover:underline ${sourceFirst ? primary : secondary}`}
                                href={sourceHref}
                                rel="noopener noreferrer"
                                target="_blank"
                            >
                                {pending ? [t('alerts.triggered.openEventSource'), sourceLabel].filter(Boolean).join(' · ') : t('home.alerts.openDocument')}
                                <ArrowUpRight aria-hidden="true" className="size-4 shrink-0" />
                            </a>
                        );
                        return (
                        <article
                            className={`min-w-0 rounded-lg border p-3 ${destination ? 'relative border-gray-700/50 bg-surface-2 transition-colors hover:border-teal-700/60 hover:bg-surface-1' : 'border-gray-700/50 bg-surface-2'}`}
                            key={item.id}
                        >
                            <div className="flex flex-wrap items-center gap-2">
                                {pending ? <Badge variant="neutral">{t('researchShared.sourceLabels.evidenceStatus.pendingReview')}</Badge> : null}
                                {(severity === 'critical' || severity === 'high') && (copy.sourceHeadline || sourceLabel) ? <Badge variant="outline">{t(SEVERITY_KEYS[severity])}</Badge> : null}
                                {sourceLabel && !pending ? <Badge variant="outline" className="min-w-0 max-w-full wrap-anywhere">{t('home.opportunities.source', { label: sourceLabel })}</Badge> : null}
                                {/* Peso con la misma etiqueta/formato que la
                                    cabecera de grupo de la bandeja: sin él, que
                                    una alta antigua pesada vaya antes que una
                                    reciente ligera se leía como desorden. */}
                                {item.portfolioWeightPct && item.portfolioWeightPct > 0 ? (
                                    <span className="text-sm tabular-nums text-teal-300">{t('alerts.triggered.groupWeight', { weight: formatNumber(item.portfolioWeightPct, { maximumFractionDigits: 1 }) })}</span>
                                ) : null}
                                <span className="text-sm text-gray-500">{t('home.changes.alertNoticeAt', { time: formatUserDateTime(item.triggeredAt ?? item.createdAt) })}</span>
                            </div>
                            <p className="mt-2 text-sm break-words font-semibold text-gray-100">{alertHeading(copy.heading, copy.dateSuffix, item.createdAt, locale)}</p>
                            {copy.sourceHeadline ? (
                                <ExternalNewsHeadline headline={copy.sourceHeadline} url={item.sourceUrl} className="mt-1 text-sm break-words text-gray-300" />
                            ) : pending ? null : (
                                <p className="mt-1 text-sm break-words text-gray-300">{copy.summary}</p>
                            )}
                            {!item.alert_type.includes('news') && <details className="relative z-10 mt-2 break-words text-sm text-gray-400"><summary className="min-h-11 cursor-pointer py-2 text-teal-300 sm:min-h-10">{t('home.alerts.originalNotice')}</summary><p className="whitespace-pre-wrap">{copy.technical}</p></details>}
                            {(item.ticker || item.sourceUrl) && (
                                <span className="mt-2 flex min-w-0 flex-wrap gap-x-4">
                                    {sourceFirst ? sourceLink : null}
                                    {item.ticker && (
                                        <IntentLink
                                            className={`inline-flex min-h-[44px] items-center text-sm wrap-anywhere hover:text-teal-300 hover:underline ${sourceFirst ? `${secondary} text-gray-300` : `${primary} text-teal-400`}`}
                                            href={alertThesisHref(item.ticker, item.id)}
                                        >
                                            {t('home.alerts.reviewThesis', { symbol: item.ticker })}
                                        </IntentLink>
                                    )}
                                    {sourceFirst ? null : sourceLink}
                                </span>
                            )}
                        </article>
                        );
                    })}
                    {/* Criterio de orden a la vista, la misma línea que la
                        bandeja: Inicio pintaba la cola sin explicarla y el
                        peso que la ordena no salía en ninguna tarjeta. */}
                    <p className="text-sm text-gray-500">{t('alerts.triggered.orderNote')}</p>
                    <p className="text-sm text-gray-500">
                        {`${alertsTotal === 1 ? t('home.alerts.rulesActiveOne') : t('home.alerts.rulesActiveOther', { n: alertsTotal })} · ${alertsBacklogNote ?? t('alerts.triggered.sampleScope')}`}
                    </p>
                </div>
            ) : alertsTotal > 0 ? (
                <div className="space-y-2">
                    {cardRules.map((alert) => (
                        <IntentLink
                            href="/alerts"
                            className="flex min-h-11 min-w-0 items-center break-words rounded px-1 -mx-1 py-0.5 text-sm text-gray-300 transition-colors hover:text-teal-200"
                            key={alert._id}
                        >
                            <span className="min-w-0 wrap-anywhere"><HomeAlertRuleLabel alert={alert} tr={t} locale={locale} /></span>
                        </IntentLink>
                    ))}
                    <p className="text-sm text-gray-500">
                        {`${alertsTotal === 1 ? t('home.alerts.rulesActiveOne') : t('home.alerts.rulesActiveOther', { n: alertsTotal })} · ${alertsBacklogNote ?? t(triggeredAlerts.length === 0 && alertOpenCount?.open === 0 ? 'home.alerts.noneTriggered' : 'home.alerts.evaluated')}`}
                    </p>
                </div>
            ) : triggeredAlerts.length > 0 || alertOpenCount === null || alertOpenCount.open > 0 ? (
                // Hay hechos abiertos automáticos sin reglas propias, o el
                // resumen de la bandeja no llegó a tiempo (null = no
                // comprobado, nunca cero): aquí no se dice
                // «sin alertas / crea la primera» contra una bandeja que
                // puede contar miles de eventos. Solo un conteo leído
                // con 0 hechos y 0 reglas llega al alta de abajo.
                <p className="text-sm text-gray-500">
                    {`${t('home.alerts.rulesActiveOther', { n: alertsTotal })} · ${alertsBacklogNote ?? t('home.alerts.evaluated')}`}
                </p>
            ) : (
                <div className="text-center py-4">
                    <p className="text-gray-400 text-sm">{t('common.states.noAlerts')}</p>
                    <p className="text-gray-500 text-sm mt-2">{t('common.states.noAlertsHint')}</p>
                    <IntentLink href="/alerts" className="mt-3 inline-flex min-h-[44px] items-center justify-center rounded-lg border border-teal-400/20 px-5 text-sm text-teal-400 transition-colors hover:text-teal-300">
                        {t('home.alerts.createFirst')}
                    </IntentLink>
                </div>
            )}
        </CardContent>
    </Card>
    );

    // 3 · Watchlist: mirada de 3 filas. La lista completa es /watchlist. 
    const watchlistCard = (
    <Card>
        <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-gray-700/50">
            <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                <Eye aria-hidden="true" className="h-5 w-5 text-teal-300" />
                {t('home.watchlist.recent')}
            </CardTitle>
            <IntentLink href="/watchlist" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-teal-300 hover:text-teal-200 text-sm transition-colors">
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
                    {watchlistStaleAt ? <p className="text-sm text-gray-500" role="status">{t('home.watchlist.cachedAt', { time: formatUserDateTime(watchlistStaleAt) })}</p> : null}
                    {/* Una sola fecha de corte canónica, la misma que en
                        watchlist, Explorar e Investigación: antes solo
                        cada fila declaraba su cierre. */}
                    <CanonicalCutoffLine locale={locale} values={watchlist.map((stock) => priceSessionDate(stock))} />
                    <div className="space-y-1">
                        {watchlist.map((stock) => (
                            <IntentLink
                                key={stock.symbol}
                                href={researchHref(stock.symbol)}
                                className="grid min-h-[44px] min-w-0 grid-cols-[minmax(0,1fr)_auto] items-start gap-x-2 gap-y-1 p-3 bg-surface-2 rounded-lg hover:bg-gray-800/80 transition-colors group"
                            >
                                <div className="flex min-w-0 items-center gap-3">
                                    <div className="min-w-0">
                                        <span className="block break-all text-white font-medium group-hover:text-teal-300 transition-colors">{stock.symbol}</span>
                                        {stock.nameUnavailable ? null : <p className="block truncate text-sm text-gray-500" title={stock.name}>{stock.name}</p>}
                                    </div>
                                </div>
                                <div className="min-w-0 text-right">
                                    {stock.price != null ? (
                                        <>
                                            <div className="text-white font-mono">{isValidCurrencyCode(stock.currency) ? formatPrice(stock.price, stock.currency) : formatNumber(stock.price)}</div>
                                            {stock.priceKind === 'close' && (
                                                <div className="text-sm text-gray-500">{stock.priceAsOf ? t('home.watchlist.close', { date: formatMarketDate(stock.priceAsOf) }) : t('home.watchlist.closeNoDate')}</div>
                                            )}
                                            <div><PriceProvenanceLine align="end" provenance={{ source: stock.priceSource, date: stock.priceAsOf, timestamp: stock.priceTimestamp, registeredAt: stock.priceRegisteredAt }} /></div>
                                            {stock.changePercent != null && (
                                                <div className={`text-sm ${changeToneClass(stock.changePercent)}`}>
                                                    {formatPercent(stock.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                                </div>
                                            )}
                                        </>
                                    ) : (
                                        <div className="font-mono text-gray-600" title={stock.noQuoteReason === 'timedOut' ? t('home.watchlist.noQuoteTimedOut') : stock.noQuoteReason === 'quoteTimedOut' ? t('home.watchlist.noQuoteProviderTimedOut') : stock.noQuoteReason === 'error' ? t('home.watchlist.noQuoteError') : t('home.watchlist.noQuoteUnavailable')}><span aria-hidden="true">&mdash;</span><span className="sr-only">{t('home.watchlist.noQuote')}</span></div>
                                    )}
                                </div>
                            </IntentLink>
                        ))}
                    </div>
                    {/* Sin cotización: UNA línea para toda la vista, no el
                        motivo repetido bajo cada fila; el motivo concreto
                        de cada una vive en el title de su guion. */}
                    {watchlist.some((stock) => stock.price == null) ? (
                        <p className="text-sm text-gray-500" data-testid="watchlist-quote-reason">{t('home.watchlist.noQuoteUnavailable')}</p>
                    ) : null}
                    <p className="text-sm text-gray-500">
                        {watchlistTotal > watchlist.length ? t('home.watchlist.lastNOfTotal', { n: watchlist.length, total: watchlistTotal }) : t('home.watchlist.totalCount', { total: watchlistTotal })} ·{' '}
                        {/* Enlace dentro de un párrafo: subrayado siempre (WCAG 2.2 SC 1.4.1),
                            no solo distinguible por el color. */}
                        <IntentLink href="/watchlist" className="inline-flex min-h-[44px] items-center text-teal-300 underline underline-offset-2">
                            {t('home.watchlist.seeFullList')}
                        </IntentLink>
                    </p>
                </div>
            ) : (
                <div className="text-center py-4">
                    <p className="text-gray-400 text-sm">{t('home.watchlist.empty')}</p>
                    {/* /watchlist tiene su propio «Añadir empresa» (con alta por
                        símbolo): es el destino directo, sin pasar por /search. */}
                    <IntentLink href="/watchlist" className="mt-2 inline-flex min-h-[44px] items-center justify-center rounded-lg border border-teal-400/30 px-4 text-sm text-teal-300 hover:bg-teal-950/30">
                        {t('home.watchlist.addCompanies')}
                    </IntentLink>
                </div>
            )}
        </CardContent>
    </Card>
    );

    // 4 · Oportunidades por valor intrínseco. Mientras carga, o sin candidatas y sin error, el bloque no se pinta (así no aparece y desaparece): una tarjeta que solo dice «ninguna» no aporta. 
    const opportunitiesBlock = (
    <>{!opportunitiesLoading && (opportunitiesError || opportunities.length > 0) && (
        <HomeOpportunitiesSection
            opportunities={opportunities}
            dcfScope={dcfScope}
            loading={opportunitiesLoading}
            error={opportunitiesError}
            minMarketCap={MIN_MARKET_CAP}
            onRetry={() => retrySection('opportunities')}
            retrying={retrying.opportunities}
        />
    )}</>
    );

    const blocks: Record<HomeBlock, ReactNode> = {
        today: todayBlock,
        market: afterToday,
        portfolio: portfolioCard,
        onboarding: onboardingCard,
        attention: <HomeAttention />,
        alerts: alertsCard,
        calendar: afterAlerts,
        watchlist: watchlistCard,
        opportunities: opportunitiesBlock,
        news,
    };

    return (
        <div className="space-y-4 sm:space-y-6">
            {/* Encabezado: el h1 es el dato accionable del día, no un saludo. */}
            <div className="flex flex-wrap items-start justify-between gap-3">
                <h1 className="text-2xl font-bold tracking-tight break-words text-gray-100 sm:text-4xl">{t('home.overview.title')}</h1>
                <div className="flex flex-wrap items-center gap-2">
                <ExperienceLevelLink />
                <button
                    type="button"
                    aria-expanded={customizing}
                    aria-controls="home-customize-panel"
                    onClick={() => setCustomizing((open) => !open)}
                    className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-gray-700/60 px-3 text-base text-gray-200 transition-colors hover:border-teal-700/60 hover:text-teal-200"
                >
                    <SlidersHorizontal aria-hidden="true" className="h-4 w-4" />
                    {t('home.customize.button')}
                </button>
                </div>
            </div>

            {!customizing && saveState === 'error' ? (
                <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-gray-200">
                    {t('home.customize.saveError')}
                    <button className="min-h-11 underline" type="button" onClick={() => applyLayout(layout)}>
                        {t('home.customize.retry')}
                    </button>
                </div>
            ) : null}
            {customizing ? (
                <HomeCustomizePanel
                    layout={layout}
                    saveState={saveState}
                    onApply={applyLayout}
                    onRetry={() => applyLayout(layout)}
                />
            ) : null}

            {/* Primera carga sincronizada: un único esqueleto (un solo
                estado de carga anunciado) hasta que la foto primaria se
                publica de una vez. Sin bloques a medias ni contadores
                cambiando según llega cada lectura. */}
            {!snapshotReady ? (
                <div data-testid="home-first-load-skeleton">
                    <span className="sr-only" role="status" aria-busy="true">{t('common.states.loading')}</span>
                    <div aria-hidden="true" className="space-y-4 sm:space-y-6">
                        <Skeleton className="h-28 w-full rounded-xl" />
                        <Skeleton className="h-64 w-full rounded-xl" />
                        <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
                            <Skeleton className="h-48 w-full rounded-xl" />
                            <Skeleton className="h-48 w-full rounded-xl" />
                        </div>
                    </div>
                </div>
            ) : visibleHomeBlocks(effectiveLayout).some((block) => isHomeBlockHalfWidth(effectiveLayout, block)) ? (
                <div className="grid gap-4 sm:gap-6 lg:grid-cols-2">
                    {visibleHomeBlocks(effectiveLayout).map((block) => (
                        <div
                            key={block}
                            className={isHomeBlockHalfWidth(effectiveLayout, block)
                                ? 'min-w-0 [&:empty]:hidden'
                                : 'min-w-0 lg:col-span-2 [&:empty]:hidden'}
                        >
                            {blocks[block]}
                        </div>
                    ))}
                </div>
            ) : visibleHomeBlocks(effectiveLayout).map((block) => (
                <Fragment key={block}>{blocks[block]}</Fragment>
            ))}
        </div>
    );
}
