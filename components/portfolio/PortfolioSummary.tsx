'use client';

import Link from 'next/link';
import { TrendingUp, TrendingDown, DollarSign, PiggyBank } from 'lucide-react';
import { useT, useFormat } from '@/lib/i18n/client';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { duplicateHoldingSymbols } from '@/lib/portfolio-scope';
import type { PortfolioSummary as PortfolioSummaryType } from '@/lib/actions/portfolio.actions';

type Props = {
  summary: PortfolioSummaryType;
};

export default function PortfolioSummary({ summary }: Props) {
  const ti = useT();
  const f = useFormat();
  // Cartera vacia: un "+0,00%" en verde sugiere ganancia donde no hay datos (F31)
  const isEmpty = summary.holdings.length === 0;
  // Sin base de coste: coste, ganancia y rendimiento son N/D, no 0 (F2).
  const costReview = summary.holdings.some((holding) => Boolean(holding.costReviewMessage));
  // Misma regla que Inicio (portfolioGainDisplay): con posiciones valoradas
  // se muestra la G/P parcial declarando la exclusión; el coste en revisión
  // de UNA posición no convierte en N/D la ganancia de las demás (A21).
  const gainDisplay = portfolioGainDisplay(summary);
  const noData = isEmpty || !gainDisplay.displayable;
  // Sin posiciones NI caja: el valor total no es 0,00 EUR real, es ausencia de datos.
  // Con caja y sin posiciones el total (la caja) sí es un dato.
  const nothingYet = isBlankPortfolio(summary);
  // Cada N/D por cartera vacía dice por qué (antes: cuatro N/D mudos junto a «Aún no tienes posiciones»).
  const emptyNote = <p className="text-xs text-gray-500 mt-1">{ti('portfolio.summary.emptyNote')}</p>;
  const isPositive = summary.totalGain >= 0;
  const excluded = summary.totalsExcluded ?? 0;
  // Ámbito declarado (discrepancia A23): el total suma todas las filas del
  // tenant sin selector de cuenta/cartera; si una empresa tiene varias
  // filas, se dice junto al total en vez de escalarlo en silencio.
  const duplicateSymbols = duplicateHoldingSymbols(summary.holdings);
  const marginDebt = summary.marginDebt ?? 0;
  const cashAssets = summary.cashAssets ?? summary.cash;
  // Motivo del N/D (W11 / auditoría 8 §3): un «N/D» pelado no dice nada.
  // Con el coste en revisión el motivo es el mensaje real del backend
  // (cost_reconciliation.message, el mismo que antes se repetía por fila en
  // Posiciones), sin inventar fecha ni intentos: la cifra viva —desde
  // cuándo y cuántos intentos— solo existe en Ajustes, donde se enlaza.
  // Sin base de coste y sin revisión, el motivo genérico verificado.
  const reviewMessages = Array.from(
    new Set(
      summary.holdings
        .map((holding) => holding.costReviewMessage)
        .filter((message): message is string => typeof message === 'string' && message.length > 0),
    ),
  );
  const noDataReason =
    noData && !isEmpty
      ? costReview
        ? (reviewMessages[0] ?? ti('portfolio.summary.costReviewNotice'))
        : ti('portfolio.summary.noDataMissingCost')
      : null;
  const noDataReasonBlock =
    noDataReason !== null ? (
      <p className="mt-1 text-xs text-amber-300/90">
        {noDataReason}{' '}
        <Link href="/settings" className="font-medium whitespace-nowrap text-amber-200 underline underline-offset-2">
          {ti('portfolio.summary.reviewInSettings')}
        </Link>
      </p>
    ) : null;
  const format = (value: number) => f.formatMoney(value, summary.baseCurrency, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  return (
    <div className="space-y-3">
      {costReview ? <p role="status" className="rounded-lg border border-amber-800/70 bg-amber-950/30 p-3 text-sm text-amber-200">{ti('portfolio.summary.costReviewNotice')}{' '}<Link href="/settings" className="font-medium whitespace-nowrap text-amber-200 underline underline-offset-2">{ti('portfolio.summary.reviewInSettings')}</Link></p> : null}
      {summary.valuationHold.length > 0 ? (
        <div className="rounded-lg border border-amber-800/70 bg-amber-950/30 p-3 text-sm text-amber-200">
          {ti(summary.valuationHold.length === 1 ? 'portfolio.valuationHoldNotice.one' : 'portfolio.valuationHoldNotice.other', { n: summary.valuationHold.length, tickers: summary.valuationHold.map((h) => h.ticker).join(', ') })}
        </div>
      ) : null}
      {duplicateSymbols.length > 0 ? (
        <div role="status" className="rounded-lg border border-amber-800/70 bg-amber-950/30 p-3 text-sm text-amber-200" data-testid="portfolio-duplicate-positions">
          {ti('portfolio.summary.duplicatePositions', { tickers: duplicateSymbols.join(', ') })}
        </div>
      ) : null}
      {summary.status === 'incomplete_fx' ? (
        <div className="rounded-lg border border-amber-800/70 bg-amber-950/30 p-3 text-sm text-amber-200">
          {ti(summary.missingFx.length === 1 ? 'portfolio.fxMissingNotice.one' : 'portfolio.fxMissingNotice.other', { n: summary.missingFx.length })}
        </div>
      ) : null}
      {/* F290: columnas por ANCHO DE CONTENIDO, no de viewport. Con sidebar
          (15rem desde md) el contenido a 768px queda en ~31rem: 4 columnas
          dejaban tarjetas de ~7rem con valores clipados y la 4ª fuera por la
          derecha. auto-fit+minmax(12rem) da 2 columnas hasta ~1280px y 4
          cuando cada tarjeta tiene sitio real para el valor. */}
      {/* P23 (18-nov, medido en Chrome a 320px): en 2 columnas la caja de
          contenido son ~104px y «GANANCIA/PÉRDIDA» (token irrompible) mide
          145px a 12px — overflow-hidden la recortaba en silencio. 1 columna
          hasta 420px (el breakpoint que ya usan los valores); desde ahí la
          etiqueta cabe en 2 columnas (>=156px). */}
      <div className="grid grid-cols-1 min-[420px]:grid-cols-2 gap-3 sm:gap-4 sm:[grid-template-columns:repeat(auto-fit,minmax(12rem,1fr))]">
      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-teal-500/40 transition-colors">
        {/* Marca de agua decorativa: en <sm queda sobre el valor y estorba la
            lectura (revisión móvil 21-oct); solo adorna desde sm. */}
        <div className="absolute top-0 right-0 hidden p-4 opacity-10 transition-opacity group-hover:opacity-20 sm:block">
          <DollarSign className="h-12 w-12 text-teal-400" />
        </div>
        <p className="text-gray-500 text-xs uppercase tracking-wider font-medium mb-1">{ti('portfolio.summary.totalValue')}</p>
        <p className="text-base min-[420px]:text-lg sm:text-2xl font-bold text-gray-100 tracking-tight tabular-nums break-words">
          {nothingYet ? ti('common.na') : format(summary.totalValue)}
        </p>
        {nothingYet ? emptyNote : (
          <p className="text-xs text-gray-500 mt-1">
            {marginDebt > 0
              ? ti('portfolio.summary.netWorthWithDebt', {
                  equity: format(summary.equityValue),
                  cash: format(cashAssets),
                  debt: format(marginDebt),
                })
              : ti('portfolio.summary.netWorth', { equity: format(summary.equityValue), cash: format(summary.cash) })}
          </p>
        )}
        {!nothingYet && summary.valuedAt ? (
          <p className="text-xs text-gray-500 mt-1" data-testid="portfolio-valued-at">
            {ti('portfolio.summary.valuedAt', { time: f.formatUserDateTime(summary.valuedAt) })}
          </p>
        ) : null}
        {!nothingYet ? (
          <p className="text-xs text-gray-500 mt-1" data-testid="portfolio-scope">
            {summary.holdings.length === 1
              ? ti('portfolio.summary.scopeOne')
              : ti('portfolio.summary.scopeMany', { n: summary.holdings.length })}
          </p>
        ) : null}
      </div>

      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-blue-500/40 transition-colors">
        {/* Marca de agua decorativa: en <sm queda sobre el valor y estorba la
            lectura (revisión móvil 21-oct); solo adorna desde sm. */}
        <div className="absolute top-0 right-0 hidden p-4 opacity-10 transition-opacity group-hover:opacity-20 sm:block">
          <PiggyBank className="h-12 w-12 text-blue-400" />
        </div>
        <p className="text-gray-500 text-xs uppercase tracking-wider font-medium mb-1">{ti('portfolio.summary.costTitle')}</p>
        <p className="text-base min-[420px]:text-lg sm:text-2xl font-bold text-gray-100 tracking-tight tabular-nums break-words">
          {noData ? ti('common.na') : format(summary.totalCost)}
        </p>
        {isEmpty ? emptyNote : noData ? noDataReasonBlock : (
          <p className="text-xs text-gray-500 mt-1">
            {ti('portfolio.summary.costNote', { value: format(summary.equityValue) })}
            {excluded > 0
              ? ti('portfolio.summary.costExcluded', { count: excluded === 1 ? ti('portfolio.summary.excludedPositionOne') : ti('portfolio.summary.excludedPositionMany', { n: excluded }) })
              : null}
          </p>
        )}
      </div>

      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-purple-500/40 transition-colors">
        {/* Marca de agua decorativa: en <sm queda sobre el valor y estorba la
            lectura (revisión móvil 21-oct); solo adorna desde sm. */}
        <div className="absolute top-0 right-0 hidden p-4 opacity-10 transition-opacity group-hover:opacity-20 sm:block">
          {!noData ? (
            isPositive ? (
              <TrendingUp className="h-12 w-12 text-good" />
            ) : (
              <TrendingDown className="h-12 w-12 text-bad" />
            )
          ) : null}
        </div>
        <p className="text-gray-500 text-xs uppercase tracking-wider font-medium mb-1">{ti('portfolio.summary.gainTitle')}</p>
        <p className={`text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight tabular-nums break-words ${noData ? 'text-gray-500' : isPositive ? 'text-good' : 'text-bad'}`}>
          {noData
            ? ti('common.na')
            : f.formatMoney(summary.totalGain, summary.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
                signDisplay: 'auto',
              })}
        </p>
        {isEmpty ? emptyNote : noData ? noDataReasonBlock : gainDisplay.partial ? (
          <p className="text-xs text-gray-400 mt-1">{ti('home.portfolio.partial')}</p>
        ) : null}
      </div>

      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-orange-500/40 transition-colors">
        <p className="text-gray-500 text-xs uppercase tracking-wider font-medium mb-1">{ti('portfolio.summary.returnTitle')}</p>
        <div className="flex items-baseline gap-2">
          <p className={`text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight tabular-nums break-words ${noData ? 'text-gray-500' : isPositive ? 'text-good' : 'text-bad'}`}>
            {noData ? ti('common.na') : f.formatPercent(summary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
          </p>
        </div>
        {isEmpty ? emptyNote : noData ? noDataReasonBlock : null}
        {/* Barra de progreso visual */}
        {!noData ? (
          <div className="w-full bg-surface-2 h-1.5 rounded-full mt-3 overflow-hidden">
            <div
              className={`h-full rounded-full ${isPositive ? 'bg-good-strong' : 'bg-bad'}`}
              style={{ width: `${Math.min(Math.abs(summary.totalGainPercent), 100)}%` }}
            />
          </div>
        ) : null}
      </div>
      </div>
    </div>
  );
}
