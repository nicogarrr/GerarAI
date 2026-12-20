'use client';

import { Suspense, use, useMemo } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { buildAllocationSlices, valuedOpenHoldings } from '@/lib/portfolio-allocation';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistoryForTearsheet, verifiedRiskCount } from '@/lib/portfolio/risk-history';
import Link from 'next/link';
import { Loader2 } from 'lucide-react';
import { CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS, cashBusinessLag, cashFreshness } from './PortfolioDataNotice';
import { netWorthBreakdown, portfolioAsOfDeclaration, portfolioAsOfWithQuality, portfolioSnapshotLag } from '@/lib/portfolio/cartera-canonical';
import { headlineReturnUnavailableText } from '@/lib/portfolio/headline-return-reason';
import PortfolioBeginnerRamp from './PortfolioBeginnerRamp';
import { InfoTip } from '@/components/ui/info-tip';
import type { PortfolioSummary as PortfolioSummaryType, PortfolioTearsheet as PortfolioTearsheetType } from '@/lib/actions/portfolio.actions';

type TearsheetStream = Promise<{ value: PortfolioTearsheetType | null; error: string | null }>;

/**
 * Carga de una tarjeta del resumen: antes el fallback era un «—» pelado,
 * indistinguible del «sin datos» final y sin plazo ni anuncio; la tarjeta se
 * veía vacía mientras llegaba el tearsheet. Ahora declara la carga en la
 * misma línea de la cifra, sin mover la tarjeta.
 */
function GlanceLoading({ label }: { label: string }) {
    return (
        <p role="status" aria-busy="true" className="flex min-h-7 items-center gap-2 text-sm font-medium text-gray-300 sm:min-h-8">
            <Loader2 aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin text-teal-400" />
            {label}
        </p>
    );
}

// Celda de riesgo: lee el tearsheet tolerante dentro de su <Suspense>. Con
// historial insuficiente la caída máxima no se pinta (con 2 sesiones es
// 0 % o 100 %): N/D con el motivo, nunca una cifra sin sentido.
function RiskCell({ promise }: { promise: TearsheetStream }) {
    const ti = useT();
    const f = useFormat();
    const { value: tearsheet, error } = use(promise);
    const metrics = tearsheet?.metrics ?? null;
    const snapshotCount = verifiedRiskCount(tearsheet?.trace?.n_snapshots);
    const enough = metrics !== null && hasEnoughRiskHistoryForTearsheet(metrics.n_observations, snapshotCount);
    if (!enough) {
        return (
            <>
                <p className="text-xl font-bold text-gray-500 sm:text-2xl">{'—'}</p>
                {/* Motivo corto junto al valor; el conteo largo de
                    sesiones/observaciones vive tras la (i): en media
                    tarjeta (360-390 px) envolvía en 6 líneas y dejaba
                    un hueco enorme bajo la tarjeta vecina. */}
                <p className="mt-1 flex flex-wrap items-center gap-1 text-sm text-gray-500">
                    {error ? ti('portfolio.glance.riskUnavailable') : ti('portfolio.glance.riskInsufficient')}
                    {!error && metrics ? (
                        <InfoTip label={ti('portfolio.glance.risk')}>
                            <p className="max-w-xs text-sm">{snapshotCount === null
                                ? ti('portfolio.tearsheetExtra.snapshotCountUnavailable', { min: MIN_SESSIONS_FOR_RISK_STATS })
                                : ti('portfolio.tearsheetExtra.insufficientNote', { n: snapshotCount, returns: metrics.n_observations, min: MIN_SESSIONS_FOR_RISK_STATS })}</p>
                        </InfoTip>
                    ) : null}
                </p>
            </>
        );
    }
    return (
        <>
            <p className="text-xl font-bold text-gray-100 sm:text-2xl">
                {f.formatPercent(metrics.max_drawdown, { fromRatio: true, digits: 2 })}
            </p>
            <p className="mt-1 text-sm text-gray-500">
                {ti('portfolio.tearsheetExtra.returnMany', { n: metrics.n_observations })}
            </p>
        </>
    );
}


/**
 * Rentabilidad titular única de Cartera: MWRR/XIRR con su periodo, leída del
 * mismo tearsheet que alimenta el detalle de Historial (donde vive el TWRR).
 * Debajo, la ganancia sobre el coste de las posiciones actuales, etiquetada
 * como tal: no es una segunda rentabilidad ni se suma a la titular.
 */
function HeadlineReturnCell({ summary, promise }: { summary: PortfolioSummaryType; promise: TearsheetStream }) {
    const ti = useT();
    const f = useFormat();
    const { value: tearsheet, error } = use(promise);
    const performance = tearsheet?.performance ?? null;
    const xirr = performance?.mwrr_xirr ?? null;
    const isEmpty = summary.holdings.length === 0;
    const gainDisplay = portfolioGainDisplay(summary);
    const costReview = summary.holdings.some((holding) => Boolean(holding.costReviewMessage));
    const gainLine = summary.totalGain !== null && gainDisplay.displayable
        ? (summary.totalGainPercent !== null
            ? ti('portfolio.summary.gainOnCostLine', {
                amount: f.formatMoney(summary.totalGain, summary.baseCurrency, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'auto' }),
                pct: f.formatPercent(summary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' }),
            })
            : ti('portfolio.summary.gainOnCostAmountLine', {
                amount: f.formatMoney(summary.totalGain, summary.baseCurrency, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'auto' }),
            })) + (gainDisplay.partial ? ` · ${ti('home.portfolio.partial')}` : '')
        : null;
    const unavailableText = xirr === null && !isEmpty
        ? (error ? ti('portfolio.tearsheetExtra.loadError') : headlineReturnUnavailableText(ti, performance?.reason, performance?.days))
        : null;
    return (
        <>
            <p className={`flex items-center gap-1 text-xl font-bold sm:text-2xl ${xirr === null ? 'text-gray-500' : xirr >= 0 ? 'text-good' : 'text-bad'}`} data-testid="portfolio-headline-return">
                {xirr === null ? '—' : f.formatPercent(xirr, { fromRatio: true, digits: 2, signDisplay: 'always' })}
                {/* En movil (<sm) el motivo largo de «no calculable» no ocupa
                    la tarjeta: vive tras la (i) junto al guion, a un toque.
                    En escritorio sigue visible en su linea de siempre. */}
                {unavailableText ? (
                    <span className="sm:hidden">
                        <InfoTip label={ti('portfolio.summary.headlineReturnTitle')}>
                            <p className="max-w-xs text-sm">{unavailableText}</p>
                        </InfoTip>
                    </span>
                ) : null}
            </p>
            {xirr !== null && performance?.start_date && performance?.end_date ? (
                <p className="mt-1 break-words text-sm text-gray-500" data-testid="portfolio-headline-return-period">
                    {ti('portfolio.summary.headlineReturnPeriod', {
                        start: f.formatDate(performance.start_date),
                        end: f.formatDate(performance.end_date),
                        days: performance.days ?? '',
                    })}
                </p>
            ) : unavailableText ? (
                <p className="mt-1 break-words text-sm text-gray-500 max-sm:hidden" data-testid="portfolio-headline-return-unavailable">
                    {unavailableText}
                </p>
            ) : null}
            {gainLine ? (
                <p data-private-amount className="mt-1 break-words text-sm text-gray-500" data-testid="portfolio-gain-on-cost">
                    {gainLine}
                </p>
            ) : !isEmpty && !gainDisplay.displayable ? (
                // En movil esta linea duplica el aviso accionable de «Hoy»
                // y la linea de coste de abajo: fuera del primer plano
                // (sigue en escritorio y el detalle tras la (i) del coste).
                <p className="mt-1 text-sm text-gray-500 max-sm:hidden" data-testid="portfolio-return-nodata-reason">
                    {ti(costReview ? 'portfolio.summary.costReviewShort' : 'portfolio.summary.noDataShort')}
                    {!costReview ? (
                        <>{' · '}<Link href="/portfolio?anadir=1" className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">{ti('home.portfolio.noCostBasisAction')}</Link></>
                    ) : null}
                </p>
            ) : null}
        </>
    );
}

/** Único titular de patrimonio del resumen. Sin un corte común no se presenta como foto actual. */
export function PortfolioNetWorth({ summary, className = '' }: { summary: PortfolioSummaryType; className?: string }) {
    const ti = useT();
    const f = useFormat();
    const nothingYet = isBlankPortfolio(summary);
    const partial = !nothingYet && (summary.status === 'incomplete_fx' || summary.status === 'incomplete_valuation');
    const freshness = summary.quality ? cashFreshness(summary.quality) : null;
    const breakdown = netWorthBreakdown(summary);
    const reconcilesTotal = breakdown.reconciles && !partial;
    const asOf = portfolioAsOfWithQuality(summary, freshness);
    const asOfDeclaration = portfolioAsOfDeclaration(asOf);
    // El desfase se mide como en la línea de frescura: caja más antigua
    // contra posición MÁS RECIENTE. asOf.positions es el corte declarado
    // (data_as_of, la posición más antigua), así que con posiciones
    // mezcladas (15 y 17 dic, caja del 11) el titular medía 2 días
    // hábiles y callaba mientras el aviso de frescura sí avisaba de que
    // la caja ya quedaba fuera de la foto. Sin quality, manda asOf.
    // Sin caja (o caja a cero) no hay desfase de caja que avisar: la
    // mezcla entre posiciones ya la declara la línea de fecha.
    const hasCashAmount = breakdown.cashAssets > 0 || breakdown.marginDebt > 0;
    const lagCash = hasCashAmount ? (freshness?.cashDate ?? (asOf.kind === 'mixed' ? asOf.cash : null)) : null;
    const lagPositions = hasCashAmount ? (freshness?.positionsNewest ?? (asOf.kind === 'mixed' ? asOf.positions : null)) : null;
    const lag = lagCash && lagPositions ? portfolioSnapshotLag(lagCash, lagPositions) : null;
    const businessLag = lagCash && lagPositions ? cashBusinessLag(lagCash, lagPositions) : null;
    const reconciliationDiff = summary.totalValue - (breakdown.equityValue + breakdown.cashNet);
    const format = (value: number) => Number.isFinite(value)
        ? f.formatMoney(value, summary.baseCurrency, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
        : '—';
    return (
        <div className={`surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3 ${className}`}>
            <h2 className="mb-1 text-sm font-semibold text-gray-200">
                {ti(partial ? 'portfolio.summary.valuedSubtotal'
                    : nothingYet || asOf.kind === 'single' ? 'portfolio.summary.totalValue'
                    : asOf.kind === 'mixed' ? 'portfolio.summary.totalValueMixedDates' : 'portfolio.summary.totalValueUnverifiedDate')}
            </h2>
            <p data-private-amount className="text-xl font-bold text-gray-100 sm:text-2xl">
                {nothingYet ? '—' : format(summary.totalValue)}
            </p>
            {partial ? <p role="note" className="mt-1 text-sm text-amber-300">{ti('portfolio.summary.valuedSubtotalNote')}</p> : null}
            {/* Una sola declaración de fecha para el total: foto única,
                mezcla de fechas o ausencia declarada. Antes, sin fecha
                de caja o con fechas iguales no se decía nada y el
                total se leía como foto de hoy. */}
            {!nothingYet ? (
                <p className={`mt-1 break-words text-sm ${asOf.kind === 'single' ? 'text-gray-500' : 'font-medium text-gray-200'}`} data-testid="portfolio-cash-positions-as-of">
                    {ti(asOfDeclaration.key, Object.fromEntries(
                        Object.entries(asOfDeclaration.dates).map(([name, date]) => [name, f.formatDate(date)]),
                    ))}
                    {/* Mismo instante de cálculo que declara Inicio
                        (valuedAt): sin él, dos pantallas con totales
                        de distinta hora parecían descuadrar. */}
                    {summary.valuedAt ? (
                        <span data-testid="portfolio-valued-at">{' · '}{ti('portfolio.summary.valuedAt', { time: f.formatUserDateTime(summary.valuedAt) })}</span>
                    ) : null}
                </p>
            ) : null}
            {!nothingYet && lag !== null && businessLag !== null && businessLag > CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS ? (
                <p role="note" className="mt-1 text-sm font-medium text-amber-300" data-testid="portfolio-net-worth-lag">
                    {ti('portfolio.summary.cashLagShort', { days: lag })}
                </p>
            ) : null}
            {!nothingYet ? (
                <p className="mt-1 break-words text-sm font-medium text-gray-200" data-testid="portfolio-net-worth-breakdown">
                    {ti(reconcilesTotal
                        ? (breakdown.hasDebt ? 'portfolio.summary.reconciliationWithDebt' : 'portfolio.summary.reconciliation')
                        : (breakdown.hasDebt ? 'portfolio.summary.unreconciledInputsWithDebt' : 'portfolio.summary.unreconciledInputs'), {
                        equity: format(breakdown.equityValue),
                        cash: format(breakdown.hasDebt ? breakdown.cashAssets : breakdown.cashNet),
                        ...(breakdown.hasDebt ? { debt: format(breakdown.marginDebt) } : {}),
                        ...(reconcilesTotal ? { total: format(summary.totalValue) } : {}),
                    })}
                </p>
            ) : null}
            {!nothingYet && !breakdown.reconciles ? (
                <p className="mt-1 break-words text-sm font-medium text-red-300" data-testid="portfolio-reconciliation-mismatch">
                    {ti('portfolio.summary.reconciliationMismatch', { diff: format(reconciliationDiff) })}
                </p>
            ) : null}
        </div>
    );
}

/** Rentabilidad titular (MWRR/XIRR), concentración y riesgo del resumen. No duplicar el patrimonio si ya está en cabecera. */
export default function PortfolioAtAGlance({ summary, tearsheet, hideNetWorth = false, mobileHierarchy = false }: { summary: PortfolioSummaryType; tearsheet: TearsheetStream; hideNetWorth?: boolean; mobileHierarchy?: boolean }) {
    const ti = useT();
    const f = useFormat();
    const nothingYet = isBlankPortfolio(summary);
    const partial = !nothingYet && (summary.status === 'incomplete_fx' || summary.status === 'incomplete_valuation');
    const largest = useMemo(() => {
        if (partial) return null;
        const known = valuedOpenHoldings(summary.holdings);
        return buildAllocationSlices(known)[0] ?? null;
    }, [partial, summary.holdings]);
    // Concentración sobre DOS bases: % de posiciones (donut) y % del
    // patrimonio neto. Con deuda, ASTS puede ser 61 % de las posiciones y
    // más del 100 % del neto: enseñar solo la primera base esconde el riesgo.
    const largestNetPct = largest && summary.totalValue > 0 ? (largest.value / summary.totalValue) * 100 : null;
    const concentrationAlert = largest !== null && (Math.abs(largest.percentage) >= 25 || (largestNetPct !== null && Math.abs(largestNetPct) >= 50));
    const format = (value: number) => Number.isFinite(value)
        ? f.formatMoney(value, summary.baseCurrency, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        })
        : '—';

    return (
        <>
        {/* Movil 360-390 px: la rentabilidad va a ancho completo
            (valor primero; periodo y ganancia sobre coste debajo en
            1-2 lineas, no en media columna envolviendo en 6) y mayor
            peso + riesgo comparten la fila siguiente. Antes eran 3
            tarjetas en 2 columnas: la tercera dejaba media fila
            vacia y la vecina corta se estiraba con un hueco enorme.
            items-start: ninguna tarjeta se estira a la altura de
            otra. La explicacion larga ya vive tras la (i). */}
        <section aria-label={ti('portfolio.glance.title')} className={`mb-4 grid min-w-0 grid-cols-2 items-start gap-2 ${hideNetWorth ? 'sm:grid-cols-3' : 'lg:grid-cols-4'} ${mobileHierarchy ? 'max-sm:order-1' : ''}`}>
            {!hideNetWorth ? <PortfolioNetWorth summary={summary} className="col-span-2 min-w-0 lg:col-span-1" /> : null}

            <div className={`surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3 col-span-2 min-w-0 ${hideNetWorth ? 'sm:col-span-1' : 'lg:col-span-1'}`}>
                <p className="mb-1 flex items-center gap-1 text-sm font-medium text-gray-400">
                    {ti('portfolio.summary.headlineReturnTitle')}
                    <InfoTip label={ti('portfolio.summary.headlineReturnTitle')}>
                        <p className="max-w-xs text-sm">{ti('portfolio.summary.headlineReturnHelp')}</p>
                    </InfoTip>
                </p>
                <Suspense fallback={<GlanceLoading label={ti('common.states.loading')} />}>
                    <HeadlineReturnCell summary={summary} promise={tearsheet} />
                </Suspense>
            </div>

            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3 min-w-0">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.glance.largestWeight')}</p>
                {partial ? (
                    <p className="text-sm text-gray-300">{ti('portfolio.glance.weightUnavailable')}</p>
                ) : largest ? (
                    <>
                        <p className="break-words text-xl font-bold tabular-nums text-gray-100 sm:text-2xl">
                            {largest.symbol} · {f.formatPercent(largest.percentage, { fromRatio: false, digits: 1 })}
                        </p>
                        <p data-private-amount className="mt-1 text-sm text-gray-500">{format(largest.value)}</p>
                    </>
                ) : (
                    <p className="text-xl font-bold text-gray-500 sm:text-2xl">{ti('portfolio.glance.empty')}</p>
                )}
            </div>

            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3 min-w-0">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.glance.risk')}</p>
                <Suspense fallback={<GlanceLoading label={ti('common.states.loading')} />}>
                    <RiskCell promise={tearsheet} />
                </Suspense>
            </div>
        </section>
        {concentrationAlert && largest ? (
            <div role="alert" data-testid="portfolio-concentration-alert" className={`mb-4 rounded-xl border border-red-500/40 bg-red-500/10 p-3 text-sm text-gray-100 ${mobileHierarchy ? 'max-sm:order-2' : ''}`}>
                <p className="break-words">
                    {largestNetPct !== null
                        ? ti('portfolio.glance.concentrationAlert', {
                            symbol: largest.symbol,
                            pctPositions: f.formatPercent(Math.abs(largest.percentage), { fromRatio: false, digits: 1 }),
                            pctNet: f.formatPercent(Math.abs(largestNetPct), { fromRatio: false, digits: 1 }),
                            shock: format(Math.abs(largest.value) * 0.2),
                            shockPct: f.formatPercent((Math.abs(largest.value) * 0.2 / Math.abs(summary.totalValue)) * 100, { fromRatio: false, digits: 1 }),
                        })
                        : ti('portfolio.glance.concentrationAlertNoNet', {
                            symbol: largest.symbol,
                            pctPositions: f.formatPercent(Math.abs(largest.percentage), { fromRatio: false, digits: 1 }),
                            shock: format(Math.abs(largest.value) * 0.2),
                        })}{' '}
                    <Link href="/portfolio/riesgo" className="inline-flex min-h-[44px] items-center font-medium text-teal-300 underline underline-offset-2">
                        {ti('portfolio.intelligence.concentrationAction')}
                    </Link>
                </p>
            </div>
        ) : null}
        {/* La explicacion por nivel es secundaria en movil: tras el
            grafico/distribucion (order-5 en Resumen), no antes. */}
        {!nothingYet ? <div className={`mb-4 ${mobileHierarchy ? 'max-sm:order-5' : ''}`}><PortfolioBeginnerRamp /></div> : null}
        </>
    );
}
