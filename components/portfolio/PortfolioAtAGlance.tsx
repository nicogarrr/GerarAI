'use client';

import { Suspense, use, useMemo } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { buildAllocationSlices } from '@/lib/portfolio-allocation';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistoryForTearsheet, verifiedRiskCount } from '@/lib/portfolio/risk-history';
import Link from 'next/link';
import { CASH_STALE_THRESHOLD_DAYS, cashFreshness } from './PortfolioDataNotice';
import { netWorthBreakdown, portfolioAsOfWithQuality, portfolioSnapshotLag } from '@/lib/portfolio/cartera-canonical';
import PortfolioBeginnerRamp from './PortfolioBeginnerRamp';
import type { PortfolioSummary as PortfolioSummaryType, PortfolioTearsheet as PortfolioTearsheetType } from '@/lib/actions/portfolio.actions';

type TearsheetStream = Promise<{ value: PortfolioTearsheetType | null; error: string | null }>;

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
                <p className="mt-1 text-sm text-gray-500">{error ? ti('portfolio.glance.riskUnavailable') : !metrics ? ti('portfolio.glance.riskInsufficient') : snapshotCount === null
                    ? ti('portfolio.tearsheetExtra.snapshotCountUnavailable', { min: MIN_SESSIONS_FOR_RISK_STATS })
                    : ti('portfolio.tearsheetExtra.insufficientNote', { n: snapshotCount, returns: metrics.n_observations, min: MIN_SESSIONS_FOR_RISK_STATS })}</p>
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

/** Único titular de patrimonio del resumen. Sin un corte común no se presenta como foto actual. */
export function PortfolioNetWorth({ summary }: { summary: PortfolioSummaryType }) {
    const ti = useT();
    const f = useFormat();
    const nothingYet = isBlankPortfolio(summary);
    const freshness = summary.quality ? cashFreshness(summary.quality) : null;
    const breakdown = netWorthBreakdown(summary);
    const asOf = portfolioAsOfWithQuality(summary, freshness);
    const lag = asOf.kind === 'mixed' ? portfolioSnapshotLag(asOf.cash, asOf.positions) : null;
    const reconciliationDiff = summary.totalValue - (breakdown.equityValue + breakdown.cashNet);
    const format = (value: number) => Number.isFinite(value)
        ? f.formatMoney(value, summary.baseCurrency, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
        : '—';
    return (
        <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3">
            <h2 className="mb-1 text-sm font-semibold text-gray-200">
                {ti(nothingYet || asOf.kind === 'single' ? 'portfolio.summary.totalValue'
                    : asOf.kind === 'mixed' ? 'portfolio.summary.totalValueMixedDates' : 'portfolio.summary.totalValueUnverifiedDate')}
            </h2>
            <p data-private-amount className="text-xl font-bold text-gray-100 sm:text-2xl">
                {nothingYet ? '—' : format(summary.totalValue)}
            </p>
            {/* Una sola declaración de fecha para el total: foto única,
                mezcla de fechas o ausencia declarada. Antes, sin fecha
                de caja o con fechas iguales no se decía nada y el
                total se leía como foto de hoy. */}
            {!nothingYet ? (
                <p className={`mt-1 break-words text-sm ${asOf.kind === 'single' ? 'text-gray-500' : 'font-medium text-gray-200'}`} data-testid="portfolio-cash-positions-as-of">
                    {asOf.kind === 'mixed'
                        ? ti('portfolio.summary.cashPositionsAsOf', {
                            cash: f.formatDate(asOf.cash),
                            positions: f.formatDate(asOf.positions),
                        })
                        : asOf.kind === 'single'
                            ? ti('portfolio.summary.asOfSingle', { date: f.formatDate(asOf.date) })
                            : asOf.kind === 'cash-undated'
                                ? ti('portfolio.summary.cashUndatedPositions', { positions: f.formatDate(asOf.positions) })
                                : asOf.kind === 'positions-undated'
                                    ? ti('portfolio.summary.positionsUndatedCash', { cash: f.formatDate(asOf.cash) })
                                    : ti('portfolio.summary.asOfUndated')}
                    {/* Mismo instante de cálculo que declara Inicio
                        (valuedAt): sin él, dos pantallas con totales
                        de distinta hora parecían descuadrar. */}
                    {summary.valuedAt ? (
                        <span data-testid="portfolio-valued-at">{' · '}{ti('portfolio.summary.valuedAt', { time: f.formatUserDateTime(summary.valuedAt) })}</span>
                    ) : null}
                </p>
            ) : null}
            {!nothingYet && lag !== null && lag >= CASH_STALE_THRESHOLD_DAYS ? (
                <p role="note" className="mt-1 text-sm font-medium text-amber-300" data-testid="portfolio-net-worth-lag">
                    {ti('portfolio.summary.cashLagShort', { days: lag })}
                </p>
            ) : null}
            {!nothingYet ? (
                <p className="mt-1 break-words text-sm font-medium text-gray-200" data-testid="portfolio-net-worth-breakdown">
                    {breakdown.hasDebt
                        ? ti('portfolio.summary.reconciliationWithDebt', {
                            equity: format(breakdown.equityValue),
                            cash: format(breakdown.cashAssets),
                            debt: format(breakdown.marginDebt),
                            total: format(summary.totalValue),
                        })
                        : ti('portfolio.summary.reconciliation', { equity: format(breakdown.equityValue), cash: format(breakdown.cashNet), total: format(summary.totalValue) })}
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

/** Rentabilidad, concentración y riesgo del resumen. No duplicar el patrimonio si ya está en cabecera. */
export default function PortfolioAtAGlance({ summary, tearsheet, hideNetWorth = false }: { summary: PortfolioSummaryType; tearsheet: TearsheetStream; hideNetWorth?: boolean }) {
    const ti = useT();
    const f = useFormat();
    const isEmpty = summary.holdings.length === 0;
    // Misma regla que Inicio (portfolioGainDisplay, A21): parcial declarado
    // en cuanto hay posiciones valoradas; N/D solo sin ninguna.
    const gainDisplay = portfolioGainDisplay(summary);
    const noData = isEmpty || !gainDisplay.displayable || summary.totalGainPercent === null;
    const nothingYet = isBlankPortfolio(summary);
    const isPositive = summary.totalGain !== null && summary.totalGain >= 0;
    const largest = useMemo(() => {
        const known = summary.holdings.filter((holding) => !holding.valueMissing && !holding.valuationHold);
        return buildAllocationSlices(known)[0] ?? null;
    }, [summary.holdings]);
    const costReview = summary.holdings.some((holding) => Boolean(holding.costReviewMessage));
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
        <section aria-label={ti('portfolio.glance.title')} className={`mb-4 grid min-w-0 grid-cols-2 gap-2 ${hideNetWorth ? 'sm:grid-cols-3' : 'lg:grid-cols-4'}`}>
            {!hideNetWorth ? <PortfolioNetWorth summary={summary} /> : null}

            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.returnTitle')}</p>
                <p className={`text-xl font-bold sm:text-2xl ${noData ? 'text-gray-500' : isPositive ? 'text-good' : 'text-bad'}`}>
                    {noData ? '—' : f.formatPercent(summary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                </p>
                {noData && !isEmpty && !(gainDisplay.displayable && summary.totalGain !== null) ? (
                    <p className="mt-1 text-sm text-gray-500" data-testid="portfolio-return-nodata-reason">
                        {ti(costReview ? 'portfolio.summary.costReviewShort' : 'portfolio.summary.noDataShort')}
                        {!costReview ? (
                            <>{' · '}<Link href="/portfolio?anadir=1" className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">{ti('home.portfolio.noCostBasisAction')}</Link></>
                        ) : null}
                    </p>
                ) : null}
                {/* Sin % pero con ganancia calculable se enseña la ganancia:
                    falta la base del porcentaje, no el coste, y el motivo
                    tras la (i) no debe decir otra cosa. */}
                {summary.totalGain !== null && gainDisplay.displayable ? (
                    <p data-private-amount className="mt-1 text-sm text-gray-500">
                        {f.formatMoney(summary.totalGain, summary.baseCurrency, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'auto' })}
                        {gainDisplay.partial ? ` · ${ti('home.portfolio.partial')}` : ''}
                    </p>
                ) : null}
            </div>

            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.glance.largestWeight')}</p>
                {largest ? (
                    <>
                        <p className="text-xl font-bold text-gray-100 sm:text-2xl">
                            {largest.symbol} · {f.formatPercent(largest.percentage, { fromRatio: false, digits: 1 })}
                        </p>
                        <p data-private-amount className="mt-1 text-sm text-gray-500">{format(largest.value)}</p>
                    </>
                ) : (
                    <p className="text-xl font-bold text-gray-500 sm:text-2xl">{ti('portfolio.glance.empty')}</p>
                )}
            </div>

            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.glance.risk')}</p>
                <Suspense fallback={<p className="text-xl font-bold text-gray-500 sm:text-2xl">—</p>}>
                    <RiskCell promise={tearsheet} />
                </Suspense>
            </div>
        </section>
        {concentrationAlert && largest ? (
            <div role="alert" data-testid="portfolio-concentration-alert" className="mb-4 rounded-xl border border-red-500/40 bg-red-500/10 p-3 text-sm text-gray-100">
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
        {!nothingYet ? <div className="mb-4"><PortfolioBeginnerRamp /></div> : null}
        </>
    );
}
