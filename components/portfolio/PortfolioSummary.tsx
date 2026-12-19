'use client';

import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import { useT, useFormat } from '@/lib/i18n/client';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { duplicateHoldingSymbols } from '@/lib/portfolio-scope';
import { netWorthBreakdown } from '@/lib/portfolio/cartera-canonical';
import type { PortfolioSummary as PortfolioSummaryType } from '@/lib/actions/portfolio.actions';

type Props = {
  summary: PortfolioSummaryType;
  /**
   * En la pestaña Resumen el valor total y la rentabilidad titular
   * (MWRR/XIRR) ya van en el resumen fijo de encima de las pestañas
   * (PortfolioAtAGlance), con la ganancia sobre coste etiquetada debajo:
   * repetir las
   * tarjetas era el mismo dato dos veces en la misma pantalla. Con
   * hideTotals queda solo el coste, que no sale arriba, y la línea de
   * valoración/ámbito que solo vivía en la tarjeta del total.
   */
  hideTotals?: boolean;
};

export default function PortfolioSummary({ summary, hideTotals = false }: Props) {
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
  const emptyNote = <p className="text-sm text-gray-400 mt-1">{ti('portfolio.summary.emptyNote')}</p>;
  const isPositive = summary.totalGain !== null && summary.totalGain >= 0;
  const excluded = summary.totalsExcluded ?? 0;
  // Ámbito declarado (discrepancia A23): el total suma todas las filas del
  // tenant sin selector de cuenta/cartera; si una empresa tiene varias
  // filas, se dice junto al total en vez de escalarlo en silencio.
  const duplicateSymbols = duplicateHoldingSymbols(summary.holdings);
  // Mismo desglose canónico que Inicio y la tarjeta de valor total:
  // bruto + caja − deuda = neto, también con caja neta negativa.
  const breakdown = netWorthBreakdown(summary);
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
  const openHoldings = summary.holdings.filter((holding) => holding.quantity !== 0);
  const onlyMissingQuotes = openHoldings.length > 0 && openHoldings.every(
    (holding) => holding.quoteMissing && !holding.fxMissing && !holding.valuationHold
      && typeof holding.cost === 'number' && Number.isFinite(holding.cost) && holding.cost > 0,
  );
  const noQuoteReason = onlyMissingQuotes ? ti('portfolio.report.pdf.noteNoQuote') : null;
  const noDataReason =
    noData && !isEmpty
      ? costReview
        ? (reviewMessages[0] ?? ti('portfolio.summary.costReviewNotice'))
        : (noQuoteReason ?? ti('portfolio.summary.noDataMissingCost'))
      : null;
  const format = (value: number | null) => f.formatMoney(value, summary.baseCurrency, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  // Diseno 2026-12-12 (orden de Nicolas): cifra principal grande, sin texto
  // pequeno decorativo ni marcas de agua; notas a 14px y en una sola linea
  // cuando dicen lo mismo (fecha + ambito). Ninguna cifra ni aviso se quita.
  // Avisos que antes eran banners amarillos grandes (coste en revisión,
  // suspensión, duplicadas, FX): el detalle vive tras la (i) del coste y
  // la frase corta accionable en la decisión diaria. Nada de muro
  // amarillo en la vista principal (captura 14-dic-2026).
  const noticeDetail = (
    <>
      {costReview ? <p>{ti('portfolio.summary.costReviewNotice')}{' '}<Link href="/settings" className="inline-flex min-h-[44px] items-center font-medium text-teal-300 underline underline-offset-2">{ti('portfolio.summary.reviewInSettings')}</Link></p> : null}
      {summary.valuationHold.length > 0 ? (
        <p>{ti(summary.valuationHold.length === 1 ? 'portfolio.valuationHoldNotice.one' : 'portfolio.valuationHoldNotice.other', { n: summary.valuationHold.length, tickers: summary.valuationHold.map((h) => h.ticker).join(', ') })}</p>
      ) : null}
      {duplicateSymbols.length > 0 ? (
        <p data-testid="portfolio-duplicate-positions">{ti('portfolio.summary.duplicatePositions', { tickers: duplicateSymbols.join(', ') })}</p>
      ) : null}
      {summary.status === 'incomplete_fx' ? (
        <p>{ti(summary.missingFx.length === 1 ? 'portfolio.fxMissingNotice.one' : 'portfolio.fxMissingNotice.other', { n: summary.missingFx.length })}</p>
      ) : null}
      {noDataReason ? <p>{noDataReason}</p> : null}
    </>
  );
  const hasNotice = costReview || summary.valuationHold.length > 0 || duplicateSymbols.length > 0
    || summary.status === 'incomplete_fx' || noDataReason !== null;
  const costInfoTip = hasNotice ? <InfoTip label={ti('portfolio.summary.costTitle')}>{noticeDetail}</InfoTip> : null;

  // En Resumen (hideTotals) el coste no es una tarjeta protagonista ni
  // deja columnas vacías en la rejilla: una línea compacta a todo el
  // ancho. Sin base de coste no sale «N/D» en primer plano: hueco
  // discreto «—» y el porqué tras la (i).
  if (hideTotals) {
    return (
      <div className="space-y-2">
        {!nothingYet ? (
          <p className="text-sm text-gray-400">
            {/* Fecha única: el as-of de caja/posiciones vive solo en la
                tarjeta de valor total (PortfolioAtAGlance), justo encima.
                Repetir aquí el instante de cálculo mezclaba tres fechas. */}
            <span data-testid="portfolio-scope">{summary.holdings.length === 1
              ? ti('portfolio.summary.scopeOne')
              : ti('portfolio.summary.scopeMany', { n: summary.holdings.length })}</span>
          </p>
        ) : null}
        <p className="flex flex-wrap items-center gap-x-2 text-sm text-gray-400" data-testid="portfolio-cost-line">
          <span>{ti('portfolio.summary.costTitle')}</span>
          <span data-private-amount className="font-semibold text-gray-100 tabular-nums">{noData ? '—' : format(summary.totalCost)}</span>
          {costInfoTip}
          {noData && !isEmpty ? (
            <span data-testid="portfolio-cost-nodata-reason">
              {costReview ? ti('portfolio.summary.costReviewShort') : (noQuoteReason ?? ti('portfolio.summary.noDataShort'))}
              {!costReview && !noQuoteReason ? (
                <>{' · '}<Link href="/portfolio?anadir=1" className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">{ti('home.portfolio.noCostBasisAction')}</Link></>
              ) : null}
            </span>
          ) : null}
          {!noData && excluded > 0 ? (
            <span>{ti('portfolio.summary.costExcluded', { count: excluded === 1 ? ti('portfolio.summary.excludedPositionOne') : ti('portfolio.summary.excludedPositionMany', { n: excluded }) })}</span>
          ) : null}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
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
      <div className={`grid grid-cols-1 items-start min-[420px]:grid-cols-2 gap-3 sm:gap-4 sm:[grid-template-columns:repeat(auto-fit,minmax(12rem,1fr))]`}>
      {!hideTotals ? (
      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-teal-500/40 transition-colors">
        <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.totalValue')}</p>
        <p data-private-amount className="text-3xl sm:text-4xl font-bold text-gray-50 tracking-tight tabular-nums break-words">
          {nothingYet ? '—' : format(summary.totalValue)}
        </p>
        {nothingYet ? emptyNote : (
          <p className="text-sm text-gray-400 mt-1">
            {breakdown.hasDebt
              ? ti('portfolio.summary.reconciliationWithDebt', {
                  equity: format(breakdown.equityValue),
                  cash: format(breakdown.cashAssets),
                  debt: format(breakdown.marginDebt),
                  total: format(summary.totalValue),
                })
              : ti('portfolio.summary.reconciliation', { equity: format(breakdown.equityValue), cash: format(breakdown.cashNet), total: format(summary.totalValue) })}
          </p>
        )}
        {!nothingYet ? (
          <p className="text-sm text-gray-400 mt-1">
            {summary.valuedAt ? <span data-testid="portfolio-valued-at">{ti('portfolio.summary.valuedAt', { time: f.formatUserDateTime(summary.valuedAt) })} · </span> : null}
            <span data-testid="portfolio-scope">{summary.holdings.length === 1
              ? ti('portfolio.summary.scopeOne')
              : ti('portfolio.summary.scopeMany', { n: summary.holdings.length })}</span>
          </p>
        ) : null}
      </div>
      ) : null}

      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-blue-500/40 transition-colors">
        <p className="flex items-center gap-1 text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.costTitle')}{costInfoTip}</p>
        <p data-private-amount className="text-xl sm:text-2xl font-bold text-gray-100 tracking-tight tabular-nums break-words">
          {noData ? '—' : format(summary.totalCost)}
        </p>
        {isEmpty ? emptyNote : noData ? null : (
          <p className="text-sm text-gray-400 mt-1">
            {ti('portfolio.summary.costNote', { value: format(summary.equityValue) })}
            {excluded > 0
              ? ti('portfolio.summary.costExcluded', { count: excluded === 1 ? ti('portfolio.summary.excludedPositionOne') : ti('portfolio.summary.excludedPositionMany', { n: excluded }) })
              : null}
          </p>
        )}
      </div>

      {!hideTotals ? (
      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-purple-500/40 transition-colors">
        <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.gainTitle')}</p>
        <p data-private-amount className={`text-xl sm:text-2xl font-bold tracking-tight tabular-nums break-words ${noData ? 'text-gray-500' : isPositive ? 'text-good' : 'text-bad'}`}>
          {noData
            ? '—'
            : f.formatMoney(summary.totalGain, summary.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
                signDisplay: 'auto',
              })}
        </p>
        {isEmpty ? emptyNote : noData ? null : gainDisplay.partial ? (
          <p className="text-sm text-gray-400 mt-1">{ti('home.portfolio.partial')}</p>
        ) : null}
      </div>

      ) : null}
      {!hideTotals ? (
      <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5 relative overflow-hidden group hover:border-orange-500/40 transition-colors">
        <p className="text-sm font-medium text-gray-400 mb-1">{ti('portfolio.summary.gainOnCostTitle')}</p>
        <div className="flex items-baseline gap-2">
          <p className={`text-xl sm:text-2xl font-bold tracking-tight tabular-nums break-words ${noData ? 'text-gray-500' : isPositive ? 'text-good' : 'text-bad'}`}>
            {noData ? '—' : f.formatPercent(summary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
          </p>
        </div>
        {isEmpty ? emptyNote : null}
        {/* Barra de progreso visual */}
        {!noData ? (
          <div className="w-full bg-surface-2 h-1.5 rounded-full mt-3 overflow-hidden">
            <div
              className={`h-full rounded-full ${isPositive ? 'bg-good-strong' : 'bg-bad'}`}
              style={{ width: `${Math.min(Math.abs(summary.totalGainPercent ?? 0), 100)}%` }}
            />
          </div>
        ) : null}
      </div>
      ) : null}
      </div>
    </div>
  );
}
