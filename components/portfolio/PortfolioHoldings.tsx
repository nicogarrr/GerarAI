'use client';

import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import { nativePnlIfContradicts } from '@/lib/portfolio-native-pnl';
import { formatNumber } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { useT, useLocale, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { t } from '@/lib/i18n/t';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Badge } from '@/components/ui/badge';
import Link from 'next/link';
import { TrackedAnalysisStatus } from '@/components/common/TrackedAnalysisStatus';
import ExtendedHoursLine from '@/components/common/ExtendedHoursLine';
import PriceProvenanceLine from '@/components/common/PriceProvenanceLine';
import { holdingGainKnown, valuationHoldLabel } from '@/lib/portfolio/holding-display';
import type { PortfolioFxRate, PortfolioHolding } from '@/lib/actions/portfolio.actions';
import { deleteHolding, refreshPortfolioHoldings } from '@/lib/actions/portfolio.actions';
import { memo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Trash2, RefreshCw, FileText } from 'lucide-react';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import AnalystTargetLine from '@/components/common/AnalystTargetLine';
import { DcaLevelChip, FairValueLine, useHoldingSignalsState } from '@/components/portfolio/HoldingSignals';
import { fairValueCoverage } from '@/lib/portfolio/holding-signals';
import { ledgerQuantityDiffers } from '@/lib/portfolio/cartera-canonical';
import { allocationWeightByHolding } from '@/lib/portfolio-allocation';
import ImportIBKRButton from '@/components/portfolio/ImportIBKRButton';
import ImportImageButton from '@/components/portfolio/ImportImageButton';
import ImportBrokerButton from '@/components/portfolio/ImportBrokerButton';
import ExportActivitiesButton from '@/components/portfolio/ExportActivitiesButton';
import { ExportTableButtons } from '@/components/ui/ExportCsvButton';
import { cn } from '@/lib/utils';
import { ABSENCE_TOKEN, majorityMissing } from '@/lib/absence';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { PlainSummary, useExperienceMode } from '@/components/ui/experience-mode';
import { showErrorToast } from '@/lib/toast';

export { holdingGainKnown } from '@/lib/portfolio/holding-display';

/** Cartera sin posiciones: estado tranquilo, no un fallo del motor. */

type Props = {
  holdings: PortfolioHolding[];
  userId: string;
  /** Caja total en divisa base; se muestra como línea propia para que
   *  Valor total = posiciones + caja cuadre a simple vista. */
  cash?: number | null;
  baseCurrency?: string;
  /** Tipos de cambio de la cartera: convierten el objetivo de analistas del ADR (USD) a la divisa de la fila. */
  fxRates?: PortfolioFxRate[];
  /** Fecha de la foto de caja (la más antigua si hay varias): la fila de
   *  caja la declara para no leerse como caja de hoy junto a posiciones
   *  de otra fecha. */
  cashAsOf?: string | null;
  positionsAsOf?: string | null;
};

/**
 * Cantidad de acciones: entera sin decimales y fraccionaria con hasta 4, como
 * en Movimientos. Con 2 fijos, 0,004 acciones se leía «0,00» y 1,2345 «1,23».
 */
export function formatQuantity(quantity: number, locale: Locale = DEFAULT_LOCALE): string {
  return formatNumber(quantity, { maximumFractionDigits: 4 }, undefined, locale);
}

/**
 * Fecha del precio de ESTA posición (``asOf`` de la valoración backend).
 * Sin ella, un cierre de hace días se leía como precio de hoy: la cabecera
 * de la ficha, watchlist y screener ya fechan su precio y Cartera no.
 * Precio sin fecha se declara («precio sin fecha»), nunca se calla.
 */
function PriceAsOfLine({ holding, ti, f }: { holding: PortfolioHolding; ti: TFunction; f: ReturnType<typeof useFormat> }) {
  if (holding.currentPrice === null) return null;
  return (
    <span className="block text-sm font-normal text-gray-500">
      {holding.asOf ? ti('portfolio.holdings.priceAsOf', { date: f.formatMarketDate(holding.asOf) }) : ti('portfolio.holdings.priceUndated')}
      <span className="block"><PriceProvenanceLine align="end" provenance={{ source: holding.priceSource, date: holding.asOf, registeredAt: holding.priceRegisteredAt }} /></span>
    </span>
  );
}

/** Fallback español para los helpers exportados usados sin hook (tests). */
const esT: TFunction = t;

/** Lista corta de símbolos para un toast: como mucho 5 en crudo y el resto contado. */
function describeSymbols(symbols: string[], ti: TFunction): string {
  const shown = symbols.slice(0, 5);
  const rest = symbols.length - shown.length;
  return `${shown.join(', ')}${rest > 0 ? ti('portfolio.holdings.symbolsMore', { rest }) : ''}`;
}

function NativePnlLine({ holding, gainKnown, format, ti, f }: { holding: PortfolioHolding; gainKnown: boolean; format: (value: number | null, currency: string) => string; ti: TFunction; f: ReturnType<typeof useFormat> }) {
  const native = nativePnlIfContradicts({
    gain: holding.gain,
    gainKnown,
    nativeGain: holding.nativeGain,
    nativeCost: holding.nativeCost,
    nativeCurrency: holding.nativeCurrency,
    baseCurrency: holding.baseCurrency,
  });
  if (!native) return null;
  const pct = native.percent == null ? '' : ` (${f.formatPercent(native.percent, { fromRatio: false, digits: 2, signDisplay: 'always' }, ABSENCE_TOKEN)})`;
  return (
    <span
      className={cn('block text-right text-sm', native.amount >= 0 ? 'text-green-400' : 'text-red-400')}
      title={ti('portfolio.holdings.nativePnlTitle', { currency: holding.baseCurrency })}
    >
      {ti('portfolio.holdings.nativePnlText', { currency: native.currency, amount: format(native.amount, native.currency), pct })}
    </span>
  );
}

/**
 * Coste medio guardado sin verificar (conciliación IBKR pendiente): se
 * muestra con la etiqueta, nunca como hecho. Sin él, la celda es N/D.
 */
function AvgCostValue({ holding, format, ti }: { holding: PortfolioHolding; format: (value: number | null, currency: string) => string; ti: TFunction }) {
    // Coste en revisión con coste medio presente (p. ej. estado no-ok con
    // average_cost): se etiqueta sin verificar, como la estimación nativa;
    // pintarlo pelado lo presentaba como coste verificado junto al aviso
    // global de revisión y la G/P N/D de la misma fila.
    if (holding.avgPrice !== null && holding.avgPrice > 0 && !holding.costReviewMessage) return <>{format(holding.avgPrice, holding.nativeCurrency)}</>;
    if (holding.avgPrice !== null && holding.avgPrice > 0) {
        return (
            <>
                {format(holding.avgPrice, holding.nativeCurrency)}{' '}
                <span className="text-sm text-gray-400" title={holding.costReviewMessage ?? undefined}>
                    ({ti('portfolio.holdings.unverifiedShort')})
                </span>
            </>
        );
    }
    const unverified = holding.avgPriceUnverified ?? null;
    if (unverified !== null && unverified > 0) {
        // La procedencia manda en la etiqueta: derivado de las operaciones
        // reales del ledger no es el extracto IBKR en revisión, y decir
        // solo «sin verificar» escondía que hay compras reales detrás.
        // La divisa es la declarada por el backend, no la asumida.
        const label = holding.costUnverifiedBasis === 'trades_ledger'
            ? ti('portfolio.holdings.ledgerShort')
            : holding.costUnverifiedBasis === 'stored_snapshot'
                ? ti('portfolio.holdings.snapshotShort')
                : ti('portfolio.holdings.unverifiedShort');
        const tradesQuantity = holding.costUnverifiedTradesQuantity;
        const quantityNote = tradesQuantity != null && Number.isFinite(tradesQuantity)
            && ledgerQuantityDiffers(tradesQuantity, holding.quantity)
            ? ti('portfolio.holdings.costQuantityMismatch', {
                trades: tradesQuantity,
                position: holding.quantity,
            })
            : null;
        return (
            <>
                {format(unverified, holding.costUnverifiedCurrency ?? holding.nativeCurrency)}{' '}
                <span
                    className="text-sm text-gray-400"
                    title={[quantityNote, holding.costReviewMessage].filter(Boolean).join(' ') || undefined}
                >
                    ({label})
                </span>
            </>
        );
    }
    return <>{ABSENCE_TOKEN}</>;
}

/**
 * G/P nativa con el coste guardado sin verificar: solo cuando la G/P en base
 * es desconocida. Es una estimación etiquetada en ámbar, no la G/P verificada.
 */
function UnverifiedPnlLine({ holding, gainKnown, format, ti, f }: { holding: PortfolioHolding; gainKnown: boolean; format: (value: number | null, currency: string) => string; ti: TFunction; f: ReturnType<typeof useFormat> }) {
    if (gainKnown) return null;
    const gain = holding.nativeGainUnverified ?? null;
    const cost = holding.nativeCostUnverified ?? null;
    if (gain === null || cost === null || cost <= 0) return null;
    const pct = ` (${f.formatPercent((gain / cost) * 100, { fromRatio: false, digits: 2, signDisplay: 'always' }, ABSENCE_TOKEN)})`;
    const currency = holding.costUnverifiedCurrency ?? holding.nativeCurrency;
    const key = holding.costUnverifiedBasis === 'trades_ledger'
        ? 'portfolio.holdings.ledgerPnlText'
        : holding.costUnverifiedBasis === 'stored_snapshot'
            ? 'portfolio.holdings.snapshotPnlText'
            : 'portfolio.holdings.unverifiedPnlText';
    return (
        <span
            className="block break-words text-right text-sm text-gray-400"
            title={holding.costReviewMessage ?? undefined}
        >
            {ti(key, { currency, amount: format(gain, currency), pct })}
        </span>
    );
}

function FxEffectLine({ holding, format, ti }: { holding: PortfolioHolding; format: (value: number | null, currency: string) => string; ti: TFunction }) {
  // Solo con divisa nativa distinta de la base y con el reparto calculado.
  if (holding.nativeCurrency === holding.baseCurrency) return null;
  if (holding.priceEffect == null || holding.fxEffect == null) return null;
  return (
    <span
      className="block text-right text-sm text-gray-400"
      title={ti('portfolio.holdings.fxEffectTitle', { native: holding.nativeCurrency, base: holding.baseCurrency })}
    >
      {ti('portfolio.holdings.fxEffectText', { price: format(holding.priceEffect, holding.baseCurrency), fx: format(holding.fxEffect, holding.baseCurrency) })}
    </span>
  );
}

/**
 * Borrar una posición borra TODAS sus filas del ledger (compras, ventas y
 * dividendos, también de años ya declarados): el informe fiscal pierde esas
 * ganancias y dividendos. El texto lo dice y señala la alternativa habitual.
 */
export function describeHoldingDeletion(symbol: string | null, ti: TFunction = esT): string {
  if (!symbol) return '';
  return ti('portfolio.holdings.deletionText', { symbol });
}

export type HoldingSort = 'value' | 'best' | 'worst' | 'symbol';

export const HOLDING_SORT_LABELS: Record<HoldingSort, string> = {
  value: esT('portfolio.holdings.sortValue'),
  best: esT('portfolio.holdings.sortBest'),
  worst: esT('portfolio.holdings.sortWorst'),
  symbol: esT('portfolio.holdings.sortSymbol'),
};

function holdingSortLabels(ti: TFunction): Record<HoldingSort, string> {
  return {
    value: ti('portfolio.holdings.sortValue'),
    best: ti('portfolio.holdings.sortBest'),
    worst: ti('portfolio.holdings.sortWorst'),
    symbol: ti('portfolio.holdings.sortSymbol'),
  };
}

/**
 * Orden de la lista de posiciones. Las filas sin dato para el criterio
 * (valor sin precio o sin tipo de cambio, G/P desconocida) van al final en vez
 * de contarse como 0 y mezclarse con las reales.
 */
/** Fecha de la caja junto a la de posiciones: sin fecha de caja se declara
 *  («caja sin fecha», como el precio sin fecha) y la de posiciones no queda
 *  escondida tras ella. Antes, caja sin fecha no pintaba línea alguna y el
 *  total mezclaba efectivo de fecha desconocida con posiciones fechadas. */
function CashAsOfLine({ cashAsOf, positionsAsOf, ti, f, className }: { cashAsOf?: string | null; positionsAsOf?: string | null; ti: TFunction; f: ReturnType<typeof useFormat>; className: string }) {
  const cashPart = cashAsOf
    ? ti('portfolio.holdings.cashAsOf', { date: f.formatDate(cashAsOf) })
    : ti('portfolio.holdings.cashUndated');
  const positionsPart = positionsAsOf && positionsAsOf !== cashAsOf
    ? ` · ${ti('portfolio.holdings.positionsAsOf', { date: f.formatDate(positionsAsOf) })}`
    : '';
  return <span className={className}>{cashPart}{positionsPart}</span>;
}

type HoldingItemProps = {
  holding: PortfolioHolding;
  /** Columnas mayoritariamente vacías: se ocultan enteras (ver padre). */
  hideAverage?: boolean;
  hideGain?: boolean;
  /** Nivel Simple: sin columnas de analistas ni DCA/valor justo (el
      detalle sigue en la ficha y en Intermedio/Experto). */
  showSignals?: boolean;
  /** Peso ya formateado: un string estable deja a memo saltarse la fila. */
  weightLabel: string;
  signals: ReturnType<typeof useHoldingSignalsState>;
  deleting: boolean;
  setConfirmSymbol: (symbol: string) => void;
  fxRates?: PortfolioFxRate[];
};

// Cada posición es un componente memoizado: abrir o cancelar «Eliminar», el
// estado «borrando» de una fila o reordenar ya no vuelve a pintar las 300
// posiciones ×2 (tarjeta móvil + fila de escritorio) — solo cambia la fila
// afectada, o el orden de las ya pintadas.
/** Tarjeta de una posición (móvil). */
const HoldingCard = memo(function HoldingCard({ holding, weightLabel, signals, deleting, setConfirmSymbol, fxRates, hideAverage, hideGain, showSignals = true }: HoldingItemProps) {
  const ti = useT();
  const locale = useLocale();
  const f = useFormat();
  const format = (value: number | null, currency: string) => f.formatMoney(value, currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const gainKnown = holdingGainKnown(holding);
  const isPositive = holding.gain !== null && holding.gain >= 0;

  return (
    <div className="rounded-xl border border-gray-700 p-4">
      <div className="flex items-center justify-between gap-2">
        <Link prefetch={false}
          href={`/research/${holding.symbol}`}
          className="flex min-h-12 min-w-0 items-center gap-3 text-teal-400 hover:text-teal-300"
        >
          <CompanyLogo ticker={holding.symbol} name={holding.name ?? holding.symbol} className="size-9 shrink-0 rounded-lg" />
          <span className="min-w-0">
            <span className="block text-base font-semibold leading-snug text-gray-100">{holding.name ?? holding.symbol}</span>
            <span className="block font-mono text-sm font-bold">{holding.symbol}</span>
          </span>
        </Link>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setConfirmSymbol(holding.symbol)}
          disabled={deleting}
          aria-busy={deleting}
          className="min-h-12 min-w-12 shrink-0 text-red-400 hover:text-red-300 hover:bg-red-950/20"
          title={ti('portfolio.holdings.deleteTitle')}
          aria-label={ti('portfolio.holdings.deleteAria', { symbol: holding.symbol })}
        >
          <Trash2 aria-hidden="true" className="h-4 w-4" />
        </Button>
      </div>
      <TrackedAnalysisStatus analysis={holding.analysis} locale={locale} />
      {/* Sin cotización o sin conversión la tarjeta era una columna de
          guiones (precio, valor, peso y G/P en N/D) sin decir por qué ni
          qué pasa con el total: estado honesto en una línea, general
          para cualquier posición sin dato de mercado utilizable. */}
      {!holding.valuationHold && (holding.quoteMissing || holding.currentPrice === null) ? (
        <p className="mt-2 rounded-lg border border-gray-800 bg-gray-800/30 px-3 py-2 text-sm leading-snug text-gray-300" data-testid="holding-no-quote-notice">{ti('portfolio.holdings.noQuoteNotice')}</p>
      ) : !holding.valuationHold && holding.fxMissing ? (
        <p className="mt-2 rounded-lg border border-gray-800 bg-gray-800/30 px-3 py-2 text-sm leading-snug text-gray-300" data-testid="holding-no-fx-notice">{ti('portfolio.holdings.noFxNotice')}</p>
      ) : null}
      {/* El aviso de coste ya no va por fila (~120 px por
          fila con el mismo texto): vive una sola vez arriba de la tabla. */}
      <dl className="mt-3 space-y-1.5 text-sm">
        <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colCurrent')}</dt><dd className="text-right font-medium text-gray-200">{holding.currentPrice === null ? ABSENCE_TOKEN : format(holding.currentPrice, holding.nativeCurrency)}<PriceAsOfLine holding={holding} ti={ti} f={f} /></dd></div>
        <div className="-mt-1 flex justify-end"><ExtendedHoursLine symbol={holding.symbol} currency={holding.nativeCurrency} /></div>
        <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colValue')}</dt><dd data-private-amount className="text-right font-semibold text-gray-100">{holding.valuationHold ? valuationHoldLabel(holding.valuationHold, locale) : holding.valueMissing ? (holding.fxMissing ? ti('portfolio.holdings.valueNoConversion') : ABSENCE_TOKEN) : format(holding.value, holding.baseCurrency)}</dd></div>
        <div className="flex justify-between gap-2"><dt className="text-gray-500"><GlossaryTerm k="peso_cartera">{ti('portfolio.holdings.colWeight')}</GlossaryTerm></dt><dd className="font-semibold text-gray-100">{weightLabel}</dd></div>
        {hideGain ? null : <div className="flex items-center justify-between gap-2">
          <dt className="text-gray-500"><GlossaryTerm k="ganancia_perdida">{ti('portfolio.holdings.colGain')}</GlossaryTerm></dt>
          <dd className="flex items-center gap-2">
            <span data-private-amount className={`font-semibold ${!gainKnown ? 'text-gray-400' : isPositive ? 'text-green-400' : 'text-red-400'}`}>
              {gainKnown ? format(holding.gain, holding.baseCurrency) : ABSENCE_TOKEN}
            </span>
            <Badge
              variant={!gainKnown ? 'outline' : isPositive ? 'default' : 'destructive'}
              className={`${!gainKnown ? 'text-gray-400' : isPositive ? 'bg-green-500/20 text-green-400 hover:bg-green-500/30' : 'bg-red-500/20 text-red-400 hover:bg-red-500/30'}`}
            >
              {gainKnown ? f.formatPercent(holding.gainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' }, ABSENCE_TOKEN) : ABSENCE_TOKEN}
            </Badge>
          </dd>
        </div>}
        <NativePnlLine holding={holding} gainKnown={gainKnown} format={format} ti={ti} f={f} />
        <UnverifiedPnlLine holding={holding} gainKnown={gainKnown} format={format} ti={ti} f={f} />
        {holding.pnlBasis === 'last_sell' && holding.markDate ? <p className="text-sm text-gray-400/90">{ti('portfolio.holdings.estimatedGainNote', { date: f.formatMarketDate(holding.markDate) })}</p> : null}
        {/* Cantidad, coste medio, fiscal, desde, efecto FX, DCA, valor
            justo y analistas viven en el «Detalle» plegado de abajo. */}
      </dl>
      {/* «Detalle» plegado: cantidad, coste medio, fiscal, desde y
          (en Intermedio/Experto) DCA, valor justo, analistas y efecto
          FX. La tarjeta muestra precio, valor, peso y G/P; el resto
          sigue a un toque, como el menú «Detalle» de escritorio.
          Antes el coste medio «en revisión» y 4 filas secundarias
          ocupaban el primer plano de cada posición en móvil. */}
      <details className="mt-3 rounded-lg border border-gray-800 px-3 py-1">
        <summary className="flex min-h-11 cursor-pointer items-center text-sm text-gray-300 hover:text-gray-100" aria-label={ti('portfolio.holdings.optionsAria', { symbol: holding.symbol })}>{ti('portfolio.holdings.options')}</summary>
        <dl className="space-y-1.5 pb-2 text-sm">
          {/* Secundario a un toque: cantidad, coste medio (con su
              «en revisión»/sin verificar), fiscal y desde. En la tarjeta
              quedan precio, valor, peso y G/P: lo esencial por posición. */}
          <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colQuantity')}</dt><dd data-private-amount className="text-gray-200">{formatQuantity(holding.quantity)}</dd></div>
          {hideAverage ? null : <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colAverage')}</dt><dd className="text-gray-200"><AvgCostValue holding={holding} format={format} ti={ti} /></dd></div>}
          {/* Dato decisional fiscal reubicado: accesible por fila, nulo honesto. */}
          <div className="flex items-center justify-between gap-2">
            <dt className="text-gray-500">{ti('portfolio.holdings.colFiscal')}</dt>
            <dd>
              {holding.fiscalBucket ? (
                <Badge
                  variant="outline"
                  className={
                    holding.fiscalBucket === 'largo_plazo'
                      ? 'border-blue-700 text-blue-300'
                      : 'border-gray-700 text-gray-400'
                  }
                >
                  {holding.fiscalBucket === 'largo_plazo' ? ti('portfolio.holdings.fiscalLong') : ti('portfolio.holdings.fiscalShort')}
                  {holding.holdingDays !== null ? ` · ${holding.holdingDays}d` : ''}
                </Badge>
              ) : (
                <span className="text-sm text-gray-500" title={ti('portfolio.holdings.fiscalNoHistory')}>{ABSENCE_TOKEN}</span>
              )}
            </dd>
          </div>
          <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colSince')}</dt><dd className="text-gray-200">{f.formatDate(holding.firstBuyDate)}</dd></div>
          {showSignals ? (<>
          <div className="flex items-center justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colDca')}</dt><dd><DcaLevelChip symbol={holding.symbol} signals={signals.signals} failed={signals.dcaFailed} slow={signals.slow} /></dd></div>
          <div className="flex items-start justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colFairValue')}</dt><dd><FairValueLine symbol={holding.symbol} price={holding.currentPrice} priceCurrency={holding.nativeCurrency} signals={signals.signals} failed={signals.fairValuesFailed} /></dd></div>
          <div className="flex items-center justify-between gap-2"><dt className="text-gray-500" title={ti('portfolio.holdings.analystTitle')}>{ti('portfolio.holdings.colAnalyst')}</dt><dd><AnalystTargetLine symbol={holding.symbol} currency={holding.nativeCurrency} referencePrice={holding.currentPrice !== null && holding.currentPrice > 0 ? holding.currentPrice : null} fxRates={fxRates} baseCurrency={holding.baseCurrency} /></dd></div>
          {gainKnown ? <FxEffectLine holding={holding} format={format} ti={ti} /> : null}
          </>) : null}
        </dl>
      </details>
    </div>

  );
});

/** Fila de una posición (tabla de escritorio). */
const HoldingRow = memo(function HoldingRow({ holding, weightLabel, signals, deleting, setConfirmSymbol, fxRates, hideAverage, hideGain, showSignals = true }: HoldingItemProps) {
  const ti = useT();
  const locale = useLocale();
  const f = useFormat();
  const format = (value: number | null, currency: string) => f.formatMoney(value, currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const gainKnown = holdingGainKnown(holding);
  const isPositive = holding.gain !== null && holding.gain >= 0;

  return (
    <TableRow className="border-gray-700 hover:bg-gray-800/50">
      <TableCell>
        <div className="flex items-center gap-2">
          <CompanyLogo ticker={holding.symbol} name={holding.name ?? holding.symbol} className="size-9 shrink-0 rounded-lg" />
          <Link prefetch={false} href={`/research/${holding.symbol}`} className="min-w-0 transition-colors hover:text-teal-300">
            <span className="block max-w-56 text-sm font-semibold leading-snug text-gray-100">{holding.name ?? holding.symbol}</span>
            <span className="block font-mono text-sm font-bold text-teal-400">{holding.symbol}</span>
          </Link><TrackedAnalysisStatus analysis={holding.analysis} locale={locale} />
          <details className="relative">
            <summary className="min-h-11 cursor-pointer rounded px-2 py-2 text-sm text-gray-400 hover:text-gray-100" aria-label={ti('portfolio.holdings.optionsAria', { symbol: holding.symbol })}>{ti('portfolio.holdings.options')}</summary>
            <div className="mt-1 min-w-36 rounded-md border border-gray-700 bg-gray-900 p-1 shadow-xl">
              {/* Dato decisional fiscal reubicado: sin columna propia, accesible aquí. */}
              <div className="border-b border-gray-800 px-2 py-1.5 text-sm">
                {holding.fiscalBucket ? (
                  <span className={holding.fiscalBucket === 'largo_plazo' ? 'text-blue-300' : 'text-gray-400'}>
                    {holding.fiscalBucket === 'largo_plazo' ? ti('portfolio.holdings.fiscalLong') : ti('portfolio.holdings.fiscalShort')}
                    {holding.holdingDays !== null ? ` · ${holding.holdingDays}d` : ''}
                  </span>
                ) : (
                  <span className="text-gray-500" title={ti('portfolio.holdings.fiscalNoHistory')}>{ti('portfolio.holdings.fiscalNa', { na: ABSENCE_TOKEN })}</span>
                )}
                <span className="block text-gray-500">{ti('portfolio.holdings.sincePrefix', { date: f.formatDate(holding.firstBuyDate) })}</span>
              </div>
              {/* El desplegable se llama «Detalle» y muestra el detalle
                  fiscal: «Eliminar» no puede ser su única acción (A12-vivo).
                  «Ver ficha» lleva a la ficha de la empresa, como el
                  símbolo de la fila. */}
              <Link prefetch={false} href={`/research/${holding.symbol}`} className="flex min-h-11 w-full items-center gap-2 rounded px-2 py-2 text-sm text-gray-300 hover:bg-gray-800 hover:text-gray-100" aria-label={ti('portfolio.holdings.viewCompanyAria', { symbol: holding.symbol })}><FileText aria-hidden="true" className="h-4 w-4" />{ti('portfolio.holdings.viewCompany')}</Link>
              <Button variant="ghost" size="sm" onClick={() => setConfirmSymbol(holding.symbol)} disabled={deleting} aria-busy={deleting} className="min-h-11 w-full justify-start gap-2 text-red-300" aria-label={ti('portfolio.holdings.deleteAriaTable', { symbol: holding.symbol })}><Trash2 aria-hidden="true" className="h-4 w-4" />{ti('portfolio.holdings.deleteCta')}</Button>
            </div>
          </details>
        </div>
      </TableCell>
      <TableCell data-private-amount className="text-right text-gray-300">
        {formatQuantity(holding.quantity)}
      </TableCell>
      {hideAverage ? null : <TableCell data-private-amount className="text-right text-gray-300">
        <AvgCostValue holding={holding} format={format} ti={ti} />
      </TableCell>}
      <TableCell className="text-right text-gray-300 font-medium">
        {holding.currentPrice === null ? ABSENCE_TOKEN : format(holding.currentPrice, holding.nativeCurrency)}
        <PriceAsOfLine holding={holding} ti={ti} f={f} />
        <ExtendedHoursLine symbol={holding.symbol} currency={holding.nativeCurrency} />
      </TableCell>
      <TableCell data-private-amount className="text-right font-semibold text-gray-100">
        {holding.valuationHold ? <Badge variant="outline">{valuationHoldLabel(holding.valuationHold, locale)}</Badge> : holding.valueMissing ? (holding.fxMissing ? <Badge variant="outline">{ti('portfolio.holdings.valueNoConversion')}</Badge> : ABSENCE_TOKEN) : format(holding.value, holding.baseCurrency)}
      </TableCell>
      <TableCell className="text-right font-semibold text-gray-100">{weightLabel}</TableCell>
      {hideGain ? null : <TableCell className="text-right">
        <div className="flex flex-col items-end gap-1">
          <span data-private-amount className={`font-semibold ${!gainKnown ? 'text-gray-400' : isPositive ? 'text-green-400' : 'text-red-400'}`}>
            {gainKnown ? format(holding.gain, holding.baseCurrency) : ABSENCE_TOKEN}
          </span>
          <Badge
            variant={!gainKnown ? 'outline' : isPositive ? 'default' : 'destructive'}
            className={`${!gainKnown ? 'text-gray-400' : isPositive ? 'bg-green-500/20 text-green-400 hover:bg-green-500/30' : 'bg-red-500/20 text-red-400 hover:bg-red-500/30'}`}
          >
            {gainKnown ? f.formatPercent(holding.gainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' }, ABSENCE_TOKEN) : ABSENCE_TOKEN}
          </Badge>
          <NativePnlLine holding={holding} gainKnown={gainKnown} format={format} ti={ti} f={f} />
          <UnverifiedPnlLine holding={holding} gainKnown={gainKnown} format={format} ti={ti} f={f} />
          {holding.pnlBasis === 'last_sell' && holding.markDate ? <p className="text-sm text-gray-400/90">{ti('portfolio.holdings.estimatedGainNote', { date: f.formatMarketDate(holding.markDate) })}</p> : null}
      {gainKnown ? <FxEffectLine holding={holding} format={format} ti={ti} /> : null}
        </div>
      </TableCell>}
      {showSignals ? (<>
      <TableCell className="text-right text-sm">
        <AnalystTargetLine symbol={holding.symbol} currency={holding.nativeCurrency} referencePrice={holding.currentPrice !== null && holding.currentPrice > 0 ? holding.currentPrice : null} fxRates={fxRates} baseCurrency={holding.baseCurrency} />
      </TableCell>
      <TableCell className="text-right text-sm">
        <div className="flex flex-col items-end gap-1">
          {/*
            Una sola línea por estado compartido: con las dos mitades caídas
            la celda pintaba dos veces el mismo texto «Señales no
            disponibles» (una por chip), el mismo patrón duplicado que A11
            #7920 quitó en /inicio; y mientras cargaba, dos «…» apilados.
            Con una sola mitad caída, cada chip sigue diciendo lo suyo.
            (La tarjeta móvil pliega DCA, valor justo, analistas y efecto FX
            en su «Detalle»: allí la etiqueta distingue cada línea.)
          */}
          {signals.signals === null ? (
            signals.slow ? (
              <span role="status" data-testid="dca-slow" className="text-sm text-gray-500" title={ti('portfolio.holdingSignals.dcaSlowTitle')}>{ti('portfolio.holdingSignals.dcaSlow')}</span>
            ) : (
              <span className="text-sm text-gray-500">…</span>
            )
          ) : signals.dcaFailed && signals.fairValuesFailed ? (
            <span className="text-sm text-gray-500" title={ti('portfolio.holdingSignals.signalsUnavailableTitle')}>{ti('portfolio.holdingSignals.signalsUnavailable')}</span>
          ) : (
            <>
              <DcaLevelChip symbol={holding.symbol} signals={signals.signals} failed={signals.dcaFailed} />
              <FairValueLine symbol={holding.symbol} price={holding.currentPrice} priceCurrency={holding.nativeCurrency} signals={signals.signals} failed={signals.fairValuesFailed} />
            </>
          )}
        </div>
      </TableCell>
      </>) : null}
    </TableRow>

  );
});

export function sortHoldings(holdings: PortfolioHolding[], sort: HoldingSort, locale: string = 'es'): PortfolioHolding[] {
  // «Mayor valor» usa el mismo subconjunto que los pesos: valor conocido sin
  // suspensión. La G/P sí exige coste (holdingGainKnown).
  const valueKnown = (h: PortfolioHolding) => !h.valueMissing && !h.valuationHold && h.value !== null;
  const gainKnown = (h: PortfolioHolding) => valueKnown(h) && holdingGainKnown(h);
  const rows = [...holdings];
  if (sort === 'symbol') return rows.sort((a, b) => a.symbol.localeCompare(b.symbol, locale));
  const known = sort === 'value' ? valueKnown : gainKnown;
  const metric = (h: PortfolioHolding) => (sort === 'value' ? h.value : h.gainPercent) ?? Number.NEGATIVE_INFINITY;
  const direction = sort === 'worst' ? 1 : -1;
  return rows.sort((a, b) => {
    const ka = known(a);
    const kb = known(b);
    if (ka !== kb) return ka ? -1 : 1;
    if (!ka) return a.symbol.localeCompare(b.symbol, locale);
    return direction * (metric(a) - metric(b)) || a.symbol.localeCompare(b.symbol, locale);
  });
}

export default function PortfolioHoldings({ holdings, userId, cash, baseCurrency, fxRates, cashAsOf, positionsAsOf }: Props) {
  const ti = useT();
  // Densidad por nivel (mismo dato, distinta presentación): Simple ve
  // valor, peso y G/P sin columnas de analistas/DCA/valor justo ni la
  // línea de cobertura; Intermedio suma esas columnas; Experto suma
  // además la cobertura de valor justo, como en Inicio.
  const experienceMode = useExperienceMode();
  const showSignals = experienceMode !== 'principiante';
  const locale = useLocale();
  const f = useFormat();
  const router = useRouter();
  const [currentHoldings, setCurrentHoldings] = useState<PortfolioHolding[]>(holdings);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [confirmSymbol, setConfirmSymbol] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [sort, setSort] = useState<HoldingSort>('value');
  const [showSmall, setShowSmall] = useState(false);
  const format = (value: number | null, currency: string) => f.formatMoney(value, currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const cashCurrency = baseCurrency ?? holdings[0]?.baseCurrency ?? 'EUR';
  const showCash = typeof cash === 'number' && cash !== 0;

  // «Posiciones actuales» son las ABIERTAS: una fila con cantidad 0 (BABA
  // vendida del todo que IBKR/import deja en la tabla, con valor rancio)
  // no es una posición: fuera de la tabla, del peso y de la cobertura de
  // valor justo (que ya excluía cantidad <= 0). Un corto (cantidad < 0)
  // sí es posición abierta y se queda.
  const openHoldings = currentHoldings.filter((holding) => holding.quantity !== 0);
  // Mismo subconjunto valorado y denominador que la distribución del
  // Resumen. El coste ausente (conciliación IBKR) no excluye del peso: se
  // pesa el valor de mercado; valuation_hold sí excluye (valor suspendido).
  // El peso es POR FILA, no por símbolo: la misma empresa puede venir en
  // varias carteras (BN en dos cuentas) y un Map por símbolo pisaba el
  // peso de una fila con el de la otra (ambas pintaban el último).
  const valuedHoldings = openHoldings.filter(
    (holding) => !holding.valueMissing && !holding.valuationHold && holding.value !== null,
  );
  const valuedTotal = valuedHoldings.reduce((sum, holding) => sum + (holding.value ?? 0), 0);
  // El peso entre posiciones divide por la exposición bruta Σ|posición|,
  // la misma base del reparto y de Riesgo: por el total firmado un corto
  // inflaba todos los pesos (150/−50 → 150 %/−50 % en vez de 75 %/−25 %)
  // y si los cortos superaban a los largos el peso salía «—» pese a
  // conocerse. Sin bruto (todo a 0) sí es desconocido y se pinta «—».
  // Helper canónico compartido con Inicio/ficha/watchlist: mismo
  // subconjunto (abiertas valoradas) y mismo denominador bruto.
  const weights = allocationWeightByHolding(valuedHoldings);
  // Dos bases cuando hay deuda (caja negativa) y todas las posiciones
  // están valoradas: el peso entre posiciones (bruto, suma 100 %) y el
  // peso sobre el patrimonio neto (posiciones + caja). Con apalancamiento
  // una posición puede ser el 61 % de las posiciones y más del 100 % del
  // neto; enseñar solo la primera base esconde ese riesgo. Sin deuda, o
  // con posiciones sin valorar (neto no reconciliable), solo la primera.
  const netEquity = typeof cash === 'number' && cash < 0 && valuedHoldings.length === openHoldings.length
    ? valuedTotal + cash
    : null;
  const weight = (holding: PortfolioHolding) => {
    const gross = f.formatPercent(weights.get(holding), { fromRatio: false, digits: 1 }, ABSENCE_TOKEN);
    if (netEquity === null || netEquity <= 0 || holding.value === null || !weights.has(holding)) return gross;
    const net = f.formatPercent((holding.value / netEquity) * 100, { fromRatio: false, digits: 1 }, ABSENCE_TOKEN);
    return `${gross} · ${ti('portfolio.holdings.weightNet', { pct: net })}`;
  };
  // Nivel DCA de tu fórmula + valor justo único (tesis o motor), una sola petición.
  const signals = useHoldingSignalsState(openHoldings.map((holding) => holding.symbol));
  // Cobertura de valor justo con el denominador declarado (símbolos
  // únicos sin caja, ver fairValueCoverage): «1 de 7» sin decir qué son
  // los 7 no cuadraba con el «3 de 4» de Inicio. Mientras carga no se
  // pinta fracción alguna; si la lectura falló se dice, no se pinta 0.
  const coverage = signals.signals ? fairValueCoverage(openHoldings, signals.signals.fairValues) : null;
  const sortedHoldings = sortHoldings(openHoldings, sort, locale);
  // Clave estable por posición (símbolo + ocurrencia en el orden de
  // entrada, antes de ordenar): con el índice de la lista ordenada,
  // reordenar cambiaba la key de cada fila y React remontaba las 24
  // tarjetas/filas pese al memo (gate 10580-10582).
  const holdingKeys = (() => {
    const seen = new Map<string, number>();
    const keys = new Map<PortfolioHolding, string>();
    for (const holding of openHoldings) {
      const occurrence = seen.get(holding.symbol) ?? 0;
      seen.set(holding.symbol, occurrence + 1);
      keys.set(holding, `${holding.symbol}-${occurrence}`);
    }
    return keys;
  })();

  // Aviso de coste global: el mismo mensaje en cada fila
  // inflaba la tabla a ~120 px por fila. Cada mensaje distinto se muestra
  // una sola vez arriba de la tabla, con las posiciones afectadas contadas.
  // El texto es el del backend (cost_reconciliation.message), sin reescribir.
  const reviewGroups = (() => {
    const counts = new Map<string, number>();
    for (const holding of openHoldings) {
      if (holding.costReviewMessage) counts.set(holding.costReviewMessage, (counts.get(holding.costReviewMessage) ?? 0) + 1);
    }
    return [...counts.entries()].map(([message, count]) => ({ message, count }));
  })();

  // Posiciones diminutas: una fila de 0,0572 acciones y
  // 4,49 € con peso 0,0 % ensucia la tabla. Peso < 0,1 % (lo que se pinta
  // como 0,0 % a un decimal) y valor conocido: se agrupan en una fila
  // colapsable, sin ocultar el dato (al expandir se ven como las demás).
  // Sin valor conocido o en suspensión no se agrupan: eso es falta de dato,
  // no polvo. Si todas fueran diminutas no se agrupa nada.
  const SMALL_WEIGHT_PCT = 0.1;
  const isSmallPosition = (holding: PortfolioHolding): boolean => {
    const pct = weights.get(holding);
    return pct !== undefined && pct < SMALL_WEIGHT_PCT && holding.value !== null && holding.value > 0;
  };
  const smallHoldings = sortedHoldings.filter(isSmallPosition);
  const groupSmall = smallHoldings.length > 0 && smallHoldings.length < sortedHoldings.length;
  const mainHoldings = groupSmall ? sortedHoldings.filter((h) => !isSmallPosition(h)) : sortedHoldings;
  const smallTotal = smallHoldings.reduce((sum, h) => sum + (h.value ?? 0), 0);
  const smallCountLabel = smallHoldings.length === 1 ? ti('portfolio.dataNotice.positionOne') : ti('portfolio.dataNotice.positionMany', { n: smallHoldings.length });
  const smallToggleLabel = showSmall
    ? ti('portfolio.holdings.smallPositionsHide')
    : ti('portfolio.holdings.smallPositionsShow', { count: smallCountLabel, total: format(smallTotal, cashCurrency) });
  const sortLabels = holdingSortLabels(ti);
  // Columnas mayoritariamente vacías (coste sin conciliar en casi toda la
  // cartera, G/P desconocida): una columna de guiones es ruido; se oculta
  // entera y el dato sigue en la ficha de cada posición.
  const hideAverage = majorityMissing(openHoldings.map((h) => (h.avgPrice ?? h.avgPriceUnverified ?? null)));
  // La G/P sin verificar (derivada del ledger o extracto con unidad
  // verificada) también es dato que enseñar etiquetado: contar solo la
  // verificada ocultaba la columna entera cuando las 7 posiciones iban
  // en revisión, y con ella la única estimación disponible.
  const hideGain = majorityMissing(openHoldings.map((h) => (holdingGainKnown(h) ? h.gain : h.nativeGainUnverified ?? null)));
  const columnCount = 9 - (hideAverage ? 1 : 0) - (hideGain ? 1 : 0) - (showSignals ? 0 : 2);

  // Sync props if they change (e.g. from server revalidation): ajuste
  // durante el render (reset al cambiar la prop), no efecto con setState.
  const [prevHoldings, setPrevHoldings] = useState(holdings);
  if (prevHoldings !== holdings) {
    setPrevHoldings(holdings);
    setCurrentHoldings(holdings);
  }

  const handleDelete = async (symbol: string) => {
    setDeleting(symbol);
    try {
      await deleteHolding(userId, symbol);
      toast.success(ti('portfolio.holdings.toastDeleted', { symbol }));
      router.refresh();
    } catch (error) {
      showErrorToast(error, { onRetry: () => handleDelete(symbol) });
    } finally {
      setDeleting(null);
    }
  };

  const handleRefresh = async () => {
    if (openHoldings.length === 0) {
      toast.info(ti('portfolio.holdings.emptyRefresh'));
      return;
    }
    setRefreshing(true);
    try {
      const result = await refreshPortfolioHoldings(openHoldings);
      if (!result.ok) {
        // La acción NO ha escrito ningún precio (p. ej. sin FINNHUB_API_KEY):
        // un toast verde sería falso. Se distingue "sin cotización" de
        // "escritura fallida".
        const parts: string[] = [];
        if (result.skipped.length > 0) parts.push(ti('portfolio.holdings.toastNoQuote', { symbols: describeSymbols(result.skipped, ti) }));
        if (result.failed.length > 0) parts.push(ti('portfolio.holdings.toastWriteFailed', { symbols: describeSymbols(result.failed, ti) }));
        toast.error(ti('portfolio.holdings.toastNoPrices', { detail: parts.join('; ') || ti('portfolio.holdings.toastNoDetail') }));
        return;
      }
      setCurrentHoldings(result.holdings);
      router.refresh();
      const attempted = result.updated.length + result.skipped.length + result.failed.length;
      if (attempted === 0) {
        toast.info(ti('portfolio.holdings.emptyRefresh'));
        return;
      }
      if (result.failed.length > 0) {
        // Parcial con escrituras fallidas: se dice qué se guardó y qué falló,
        // y si además la relectura falló se declara en el mismo aviso (la
        // vista no refleja lo que SÍ se escribió).
        toast.error(
          ti('portfolio.holdings.toastPartial', { updated: result.updated.length, attempted, symbols: describeSymbols(result.failed, ti) })
            + (result.holdingsStale ? ti('portfolio.holdings.toastStaleSuffix') : ''),
        );
        return;
      }
      if (result.holdingsStale) {
        // Los precios SÍ se grabaron; lo que falló fue releer el servidor.
        toast.info(ti('portfolio.holdings.toastStaleInfo'));
        return;
      }
      if (result.skipped.length > 0) {
        // Parcial: se actualizó, pero no todo. El recuento lo declara.
        toast.info(
          ti('portfolio.holdings.toastPartialUpdate', { updated: result.updated.length, attempted, symbols: describeSymbols(result.skipped, ti) }),
        );
        return;
      }
      const total = result.updated.length;
      toast.success(`${total} ${total === 1 ? ti('portfolio.holdings.priceUpdatedOne') : ti('portfolio.holdings.priceUpdatedMany')}`);
    } catch (error) {
      showErrorToast(error, { onRetry: handleRefresh });
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 pb-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 space-y-1">
          <CardTitle as="h2" className="text-gray-100">{ti('portfolio.holdings.title')}</CardTitle>
          <p className="text-sm font-normal text-gray-500">
            {ti('portfolio.holdings.pnlNote', { currency: cashCurrency })}
          </p>
          {experienceMode === 'avanzado' && coverage && coverage.total > 0 ? (
            <p className="flex items-center gap-1 text-sm font-normal text-gray-500" data-testid="fair-value-coverage">
              <span>
                {signals.fairValuesFailed
                  ? ti('portfolio.holdings.fairValueCoverageFailed')
                  : ti('portfolio.holdings.fairValueCoverage', { withFair: coverage.withFairValue, total: coverage.total })
                    // «1 de 7» a secas no decía qué pasa con las otras 6:
                    // las orientativas (no publicables, antiguas o fuera
                    // de banda) se cuentan aparte, etiquetadas en su fila
                    // y nunca como señal.
                    + (coverage.indicative.length > 0
                        ? ti('portfolio.holdings.fairValueCoverageIndicative', { n: coverage.indicative.length })
                        : '')}
              </span>
              <InfoTip label={ti('portfolio.holdings.colFairValue')}><p>{ti('portfolio.holdings.fairValueCoverageHelp')}</p></InfoTip>
            </p>
          ) : null}
        </div>
        {/* Sin posiciones ni caja, las acciones de importación ya van en el
            estado vacío de abajo: repetirlas en la cabecera (con «Actualizar»
            deshabilitado) era el mismo bloque dos veces en la pantalla. */}
        {openHoldings.length === 0 && !showCash ? null : (
        <div className="flex flex-wrap items-center gap-2">
        <ImportIBKRButton userId={userId} />
        <ImportBrokerButton />
        <ExportActivitiesButton />
        {/* Posiciones tal como se ven: CSV/Excel/PDF sin pasar por /export.
            Los null quedan vacíos, nunca un 0 inventado. */}
        <ExportTableButtons
          title={ti('portfolio.holdings.title')}
          filename="cartera-posiciones"
          labels={{ csv: ti('portfolio.holdings.exportCsv'), excel: ti('portfolio.holdings.exportExcel'), pdf: ti('portfolio.holdings.exportPdf') }}
          headers={[ti('portfolio.holdings.colSymbol'), ti('portfolio.holdings.colName'), ti('portfolio.holdings.colQuantity'), ti('portfolio.holdings.colAverage'), ti('portfolio.holdings.colCurrent'), ti('portfolio.holdings.colValue'), ti('portfolio.holdings.colGain'), ti('portfolio.holdings.colGainPercent'), ti('portfolio.holdings.colCurrency'), ti('portfolio.holdings.colBaseCurrency'), ti('portfolio.holdings.colSince')]}
          rows={openHoldings.map((holding) => [holding.symbol, holding.name ?? null, holding.quantity, holding.avgPrice, holding.currentPrice, holding.value, holding.gain, holding.gainPercent, holding.nativeCurrency, holding.baseCurrency, holding.firstBuyDate])}
        />
        <ImportImageButton />
        <Button
          variant="outline"
          size="sm"
          onClick={handleRefresh}
          disabled={refreshing || openHoldings.length === 0}
          aria-busy={refreshing}
          className="h-11 border-gray-600 text-gray-300 hover:bg-gray-700 hover:text-white"
        >
          <RefreshCw aria-hidden="true" className={cn("h-4 w-4 mr-2", refreshing && "animate-spin")} />
          {ti('portfolio.holdings.refresh')}
        </Button>
        </div>
        )}
      </CardHeader>
      <CardContent>
        {openHoldings.length > 0 ? (
        <div className="mb-3">
          <PlainSummary nextStep={ti('portfolio.holdings.plainNext')}>
            {ti('portfolio.holdings.plainSummary')}
          </PlainSummary>
        </div>
        ) : null}
        {reviewGroups.length > 0 ? (
          <div role="status" className="mb-3 rounded-lg border border-gray-700/70 bg-gray-800/30 p-3 text-sm text-gray-300">
            {reviewGroups.map(({ message, count }) => (
              <p key={message} className="mt-1 first:mt-0">
                {ti('portfolio.holdings.costReviewGlobal', { count: count === 1 ? ti('portfolio.dataNotice.positionOne') : ti('portfolio.dataNotice.positionMany', { n: count }), message })}
              </p>
            ))}
          </div>
        ) : null}
        {openHoldings.length === 0 && !showCash ? (
          <div className="text-center py-8">
            <p className="text-gray-400">{ti('portfolio.holdings.empty')}</p>
            <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
              <ImportIBKRButton userId={userId} />
              <ImportBrokerButton />
              <ImportImageButton />
            </div>
          </div>
        ) : (
          <>
            {openHoldings.length > 1 ? (
              <label className="mb-3 flex items-center justify-end gap-2 text-sm text-gray-400">
                {ti('portfolio.holdings.sortLabel')}
                <select
                  value={sort}
                  onChange={(event) => setSort(event.target.value as HoldingSort)}
                  className="min-h-11 rounded-md border border-gray-700 bg-gray-800 px-2 text-gray-100"
                >
                  {(Object.keys(sortLabels) as HoldingSort[]).map((key) => (
                    <option key={key} value={key}>{sortLabels[key]}</option>
                  ))}
                </select>
              </label>
            ) : null}
            {/* Móvil: cards sin scroll horizontal */}
            <div className="space-y-3 xl:hidden">
              {mainHoldings.map((holding) => (
                  <HoldingCard
                    key={holdingKeys.get(holding)}
                    holding={holding}
                    weightLabel={weight(holding)}
                    signals={signals}
                    deleting={deleting === holding.symbol}
                    setConfirmSymbol={setConfirmSymbol}
                    fxRates={fxRates}
                    hideAverage={hideAverage}
                    hideGain={hideGain}
                    showSignals={showSignals}
                  />
                ))}
              {groupSmall ? (
                <button
                  type="button"
                  onClick={() => setShowSmall((v) => !v)}
                  aria-expanded={showSmall}
                  className="flex min-h-11 w-full items-center justify-between rounded-xl border border-dashed border-gray-700 px-4 py-2 text-left text-sm text-gray-300 hover:border-gray-500 hover:text-gray-100"
                >
                  {smallToggleLabel}
                </button>
              ) : null}
              {groupSmall && showSmall ? smallHoldings.map((holding) => (
                  <HoldingCard
                    key={holdingKeys.get(holding)}
                    holding={holding}
                    weightLabel={weight(holding)}
                    signals={signals}
                    deleting={deleting === holding.symbol}
                    setConfirmSymbol={setConfirmSymbol}
                    fxRates={fxRates}
                    hideAverage={hideAverage}
                    hideGain={hideGain}
                    showSignals={showSignals}
                  />
                )) : null}
              {showCash && (
                <div className="rounded-xl border border-gray-700 border-dashed p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-lg font-bold text-gray-300">{ti('portfolio.holdings.cash')}</span>
                  </div>
                  <p className="mt-1"><CashAsOfLine cashAsOf={cashAsOf} positionsAsOf={positionsAsOf} ti={ti} f={f} className="text-sm text-gray-500" /></p>
                  <dl className="mt-3 space-y-1.5 text-sm">
                    <div className="flex justify-between gap-2"><dt className="text-gray-500">{ti('portfolio.holdings.colValue')}</dt><dd className="font-semibold text-gray-100">{format(cash, cashCurrency)}</dd></div>
                  </dl>
                </div>
              )}
            </div>
            {/* Escritorio: la acción se despliega junto al símbolo, sin columna propia. */}
            <div className="hidden overflow-x-auto xl:block">
            <Table regionLabel={ti('portfolio.holdings.tableRegion')}>
              <TableCaption className="sr-only">{ti('portfolio.holdings.tableCaption')}</TableCaption>
              <TableHeader>
                <TableRow className="hover:bg-transparent border-gray-700">
                  <TableHead className="text-gray-400">{ti('portfolio.holdings.colSymbol')}</TableHead>
                  <TableHead className="text-right text-gray-400">{ti('portfolio.holdings.colQuantity')}</TableHead>
                  {hideAverage ? null : <TableHead className="text-right text-gray-400">{ti('portfolio.holdings.colAverage')}</TableHead>}
                  <TableHead className="text-right text-gray-400">{ti('portfolio.holdings.colCurrent')}</TableHead>
                  <TableHead className="text-right text-gray-400">{ti('portfolio.holdings.colValue')}</TableHead>
                  <TableHead className="text-right text-gray-400"><GlossaryTerm k="peso_cartera">{ti('portfolio.holdings.colWeight')}</GlossaryTerm></TableHead>
                  {hideGain ? null : <TableHead className="text-right text-gray-400"><GlossaryTerm k="ganancia_perdida">{ti('portfolio.holdings.colGain')}</GlossaryTerm></TableHead>}
                  {showSignals ? (<>
                  <TableHead className="text-right text-gray-400" title={ti('portfolio.holdings.analystTitle')}>{ti('portfolio.holdings.colAnalyst')}</TableHead>
                  <TableHead className="text-right text-gray-400" title={ti('portfolio.holdings.dcaFairTitle')}>{ti('portfolio.holdings.colDcaFair')}</TableHead>
                  </>) : null}

                </TableRow>
              </TableHeader>
              <TableBody>
                {mainHoldings.map((holding) => (
                    <HoldingRow
                      key={holdingKeys.get(holding)}
                      holding={holding}
                      weightLabel={weight(holding)}
                      signals={signals}
                      deleting={deleting === holding.symbol}
                      setConfirmSymbol={setConfirmSymbol}
                      fxRates={fxRates}
                      hideAverage={hideAverage}
                      hideGain={hideGain}
                      showSignals={showSignals}
                    />
                  ))}
                {groupSmall ? (
                  <TableRow className="border-gray-700 hover:bg-gray-800/50">
                    <TableCell colSpan={columnCount}>
                      <button
                        type="button"
                        onClick={() => setShowSmall((v) => !v)}
                        aria-expanded={showSmall}
                        className="flex min-h-11 w-full items-center justify-between rounded-md px-2 py-2 text-left text-sm text-gray-300 hover:text-gray-100"
                      >
                        {smallToggleLabel}
                      </button>
                    </TableCell>
                  </TableRow>
                ) : null}
                {groupSmall && showSmall ? smallHoldings.map((holding) => (
                    <HoldingRow
                      key={holdingKeys.get(holding)}
                      holding={holding}
                      weightLabel={weight(holding)}
                      signals={signals}
                      deleting={deleting === holding.symbol}
                      setConfirmSymbol={setConfirmSymbol}
                      fxRates={fxRates}
                      hideAverage={hideAverage}
                      hideGain={hideGain}
                      showSignals={showSignals}
                    />
                  )) : null}
                {showCash && (
                  <TableRow className="border-gray-700 border-dashed hover:bg-gray-800/50">
                    <TableCell>
                      <span className="font-bold text-gray-300">{ti('portfolio.holdings.cash')}</span>
                      <CashAsOfLine cashAsOf={cashAsOf} positionsAsOf={positionsAsOf} ti={ti} f={f} className="block text-sm font-normal text-gray-500" />
                    </TableCell>
                    <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>
                    {hideAverage ? null : <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>}
                    <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>
                    <TableCell className="text-right font-semibold text-gray-100">
                      {format(cash, cashCurrency)}
                    </TableCell>
                    <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>
                    {hideGain ? null : <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>}
                    {showSignals ? (<>
                    <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>
                    <TableCell className="text-right text-gray-500">{ABSENCE_TOKEN}</TableCell>
                    </>) : null}

                  </TableRow>
                )}
              </TableBody>
            </Table>
            </div>
          </>
        )}
      </CardContent>
      <ConfirmDialog
        open={confirmSymbol !== null}
        onOpenChange={(next) => { if (!next) setConfirmSymbol(null); }}
        title={ti('portfolio.holdings.confirmTitle')}
        description={describeHoldingDeletion(confirmSymbol, ti)}
        confirmLabel={ti('portfolio.holdings.confirmCta')}
        onConfirm={() => { if (confirmSymbol) handleDelete(confirmSymbol); }}
      />
    </Card>
  );
}
