'use client';

import { Suspense, use, useMemo } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { buildAllocationSlices } from '@/lib/portfolio-allocation';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistoryForTearsheet, verifiedRiskCount } from '@/lib/portfolio/risk-history';
import Link from 'next/link';
import { cashFreshness } from './PortfolioDataNotice';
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

/**
 * Resumen fijo de la cartera, encima de las pestañas: valor total,
 * rentabilidad, mayor peso y riesgo. Se ve igual en todas las pestañas;
 * el detalle (coste, ganancia, donut, estadísticas) sigue en Resumen.
 * Sin ninguna posición valorada la rentabilidad es N/D, no 0 (misma regla
 * que Inicio y PortfolioSummary: portfolioGainDisplay); el mayor peso usa el denominador del donut
 * (solo posiciones con valor conocido, sin caja).
 */
export default function PortfolioAtAGlance({ summary, tearsheet }: { summary: PortfolioSummaryType; tearsheet: TearsheetStream }) {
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
    // Fechas caja/posiciones: las del resumen y, si el backend no las
    // trae, las de calidad de datos (misma fuente que la línea de
    // frescura). Sin este respaldo el total mezclaba fechas sin decirlo
    // cuando cash_as_of/data_as_of venían nulos pero quality sí fechaba.
    const freshness = summary.quality ? cashFreshness(summary.quality) : null;
    const cashAsOf = summary.cashAsOf ?? freshness?.cashDate ?? null;
    const positionsAsOf = summary.positionsAsOf ?? freshness?.positionsDate ?? null;
    const costReview = summary.holdings.some((holding) => Boolean(holding.costReviewMessage));
    const marginDebt = summary.marginDebt ?? 0;
    const cashAssets = summary.cashAssets ?? summary.cash;
    const format = (value: number) => Number.isFinite(value)
        ? f.formatMoney(value, summary.baseCurrency, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        })
        : '—';

    return (
        <section aria-label={ti('portfolio.glance.title')} className="mb-4 grid grid-cols-2 gap-2 lg:grid-cols-4">
            <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-3">
                <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.totalValue')}</p>
                <p data-private-amount className="text-xl font-bold text-gray-100 sm:text-2xl">
                    {nothingYet ? '—' : format(summary.totalValue)}
                </p>
                {!nothingYet ? (
                    <p className="mt-1 text-sm text-gray-500">
                        {marginDebt > 0
                            ? ti('portfolio.summary.netWorthWithDebt', {
                                equity: format(summary.equityValue),
                                cash: format(cashAssets),
                                debt: format(marginDebt),
                            })
                            : ti('portfolio.summary.netWorth', { equity: format(summary.equityValue), cash: format(summary.cash) })}
                    </p>
                ) : null}
                {!nothingYet && cashAsOf && positionsAsOf && cashAsOf !== positionsAsOf ? (
                    <p className="mt-1 text-sm text-gray-500" data-testid="portfolio-cash-positions-as-of">
                        {ti('portfolio.summary.cashPositionsAsOf', {
                            cash: f.formatDate(cashAsOf),
                            positions: f.formatDate(positionsAsOf),
                        })}
                    </p>
                ) : !nothingYet && summary.cash !== 0 && positionsAsOf && !cashAsOf ? (
                    <p className="mt-1 text-sm text-gray-500" data-testid="portfolio-cash-positions-as-of">
                        {ti('portfolio.dataNotice.freshnessUnknownShort')}
                    </p>
                ) : null}
            </div>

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
    );
}
