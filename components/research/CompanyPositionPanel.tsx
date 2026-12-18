import Link from 'next/link';

import { Panel } from '@/components/ui/panel';
import { ABSENCE_TOKEN } from '@/lib/absence';
import type { CompanyHoldingContext } from '@/lib/actions/portfolio.actions';
import { addTransactionHref } from '@/lib/portfolio/add-dialog-link';
import { createFormatters, isValidCurrencyCode, type Formatters } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { valuationHoldReason } from '@/lib/portfolio/forecast-excluded-reason';
import { createTranslator } from '@/lib/i18n/translate';

const money = (fmt: Formatters, value: number | null, currency: string) =>
    value === null || !isValidCurrencyCode(currency) ? null : fmt.formatMoney(value, currency, { signDisplay: 'auto' });

/**
 * La posición real (IBKR o manual) dentro de la ficha: la tesis y la decisión
 * se leen junto a lo que de verdad tienes. Mismas cifras y avisos que Cartera
 * (coste en revisión, valoración en suspensión, divisa sin tipo de cambio);
 * nada se rellena con ceros.
 *
 * Jerarquía de lectura (rediseño 2026-12-12, ficha ASTS «en bruto»): manda la
 * cifra principal —valor actual y peso en cartera—; segunda línea, la
 * plusvalía y el precio medio frente al actual en lenguaje llano; el detalle
 * (acciones, primera compra, enlaces) queda en una fila discreta al final.
 * Solo cambia la presentación: las lecturas y los condicionales de honestidad
 * son los de siempre.
 */
export function CompanyPositionPanel({ context, locale = DEFAULT_LOCALE }: { context: CompanyHoldingContext | null; locale?: Locale }) {
    if (context === null || context.status === 'not_held') return null;
    const t = createTranslator(locale);
    const fmt = createFormatters(locale);
    const { formatDate, formatNumber, formatPercent, formatPrice } = fmt;
    const NA = fmt.na;
    // Ausencia en cifra principal: guion discreto, no un «N/D» a tamaño titular.
    const absence = <span className="text-gray-500"><span aria-hidden="true">{ABSENCE_TOKEN}</span><span className="sr-only">{NA}</span></span>;
    if (context.status === 'error') {
        return <Panel density="compact" title={t('research.positionPanel.title')}>
            <p className="text-sm text-gray-300" role="status">{t('research.positionPanel.loadFailed')} {t('research.positionPanel.errorHint')}</p>
            <Link className="mt-2 inline-flex min-h-11 items-center text-sm text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href="/portfolio">{t('research.positionPanel.goToPortfolio')}</Link>
        </Panel>;
    }
    const { holding, weightPercent, positionsAsOf } = context;
    const base = holding.baseCurrency;
    const native = holding.nativeCurrency;
    const valueKnown = !holding.valueMissing && !holding.valuationHold && holding.value !== null;
    // Coste nativo (precio medio en la divisa del valor) y coste en divisa base
    // son dos datos distintos: si solo falta el tipo de cambio histórico de una
    // compra, el coste medio sigue siendo conocido y no se rotula «desconocido».
    const nativeCostKnown = !holding.costReviewMessage && holding.avgPrice !== null && holding.avgPrice > 0;
    const costKnown = nativeCostKnown && holding.cost !== null && holding.cost > 0 && holding.gain !== null;
    const value = valueKnown ? money(fmt, holding.value, base) : null;
    const estimatedFromSale = holding.quoteMissing === true && holding.pnlBasis === 'last_sell';
    const gain = valueKnown && costKnown && (!holding.quoteMissing || estimatedFromSale) ? money(fmt, holding.gain, base) : null;
    const nativeGain = nativeCostKnown && !holding.valuationHold && (!holding.quoteMissing || estimatedFromSale) && native !== base ? money(fmt, holding.nativeGain, native) : null;
    const asOf = positionsAsOf ? formatDate(positionsAsOf) : null;
    const nativePrice = (price: number) => isValidCurrencyCode(native) ? formatPrice(price, native) : formatNumber(price);
    // «Compraste a X, hoy vale Y» solo cuando ambas cifras son de verdad eso:
    // coste medio verificado y cotización actual. Sin cotización real el
    // precio guardado es el de la última operación (o una venta), no el de
    // hoy; en suspensión no hay precio actual que mostrar. En esos casos el
    // coste medio sigue visible, rotulado, en la fila de detalle.
    const boughtVsToday = nativeCostKnown && !holding.valuationHold && !holding.quoteMissing
        && holding.currentPrice !== null && holding.currentPrice > 0
        ? t('research.positionPanel.boughtVsToday', { avg: nativePrice(holding.avgPrice as number), current: nativePrice(holding.currentPrice) })
        : null;
    return <Panel density="compact" descriptionMode="inline" description={asOf ? t('research.positionPanel.asOf', { date: asOf }) : t('research.positionPanel.noDate')} title={t('research.positionPanel.title')}>
        {/* Cifra principal: cuánto vale hoy y cuánto pesa en la cartera. */}
        <dl className="flex flex-wrap items-end gap-x-6 gap-y-2">
            <div className="min-w-0">
                <dt className="text-sm font-medium text-gray-400">{t('research.positionPanel.value')}</dt>
                <dd className="mt-0.5 text-3xl font-bold leading-tight tabular-nums text-gray-50 sm:text-4xl">{value ?? absence}</dd>
            </div>
            <div className="ml-auto text-right">
                <dt className="text-sm font-medium text-gray-400">{t('research.positionPanel.weight')}</dt>
                <dd className="mt-0.5 text-xl font-semibold leading-tight tabular-nums text-gray-100">{weightPercent === null ? absence : formatPercent(weightPercent, { fromRatio: false })}</dd>
                {weightPercent !== null ? <dd className="text-sm text-gray-400">{t('research.positionPanel.weightNote')}</dd> : null}
            </div>
        </dl>
        {/* Segunda línea: cuánto ganas o pierdes, en € y en %. */}
        <dl className="mt-3">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <dt className="text-sm text-gray-500">{t('research.positionPanel.unrealizedGain')}</dt>
                <dd className={`text-lg font-semibold tabular-nums ${gain === null || holding.gain === null ? 'text-gray-100' : holding.gain > 0 ? 'text-emerald-300' : holding.gain < 0 ? 'text-red-300' : 'text-gray-100'}`}>
                    {gain ? `${gain} (${formatPercent(holding.gainPercent, { fromRatio: false, signDisplay: 'always' })})` : absence}
                </dd>
                {nativeGain ? <dd className="text-sm tabular-nums text-gray-400">{t('research.positionPanel.nativeGain', { amount: nativeGain, currency: native })}</dd> : null}
            </div>
        </dl>
        {boughtVsToday ? <p className="mt-1 text-sm text-gray-300">{boughtVsToday}</p> : null}
        {holding.valuationHold ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.valuationHold', { reason: valuationHoldReason(holding.valuationHold.reason, locale) })}</p> : null}
        {estimatedFromSale && !holding.valuationHold ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.estimatedGain', { date: holding.markDate ? formatDate(holding.markDate) : NA })}</p> : null}
        {holding.quoteMissing && !estimatedFromSale && !holding.valuationHold ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.noQuote')}</p> : null}
        {!holding.valuationHold && holding.valueMissing ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.noValue', { currency: base })}</p> : null}
        {!nativeCostKnown && !holding.costReviewMessage ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.costUnknown')}</p> : null}
        {nativeCostKnown && !costKnown ? <p className="mt-3 text-sm text-gray-300" role="status">{t('research.positionPanel.noBaseCost', { currency: base })}</p> : null}
        {holding.costReviewMessage ? <p className="mt-3 text-sm text-gray-300" role="status">{holding.costReviewMessage}</p> : null}
        {/* Detalle secundario en fila discreta: no compite con la cifra. El
            coste medio solo aparece aquí cuando la frase llana no puede
            decirlo (en revisión, desconocido o sin cotización de hoy). */}
        <dl className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-t border-gray-700/60 pt-3 text-sm">
            <div className="flex items-baseline gap-1.5"><dt className="text-gray-500">{t('research.positionPanel.shares')}</dt><dd className="font-medium tabular-nums text-gray-200">{formatNumber(holding.quantity, { maximumFractionDigits: 6 })}</dd></div>
            {boughtVsToday === null ? <div className="flex items-baseline gap-1.5"><dt className="text-gray-500">{t('research.positionPanel.avgCost')}</dt><dd className="font-medium tabular-nums text-gray-200">
                {holding.costReviewMessage && holding.avgPriceUnverified != null && holding.avgPriceUnverified > 0
                    // La misma estimación etiquetada que Cartera: derivable
                    // del ledger/extracto no es un «en revisión» a secas.
                    ? <>{nativePrice(holding.avgPriceUnverified)} <span className="text-sm text-gray-400">({t(holding.costUnverifiedBasis === 'trades_ledger' ? 'portfolio.holdings.ledgerShort' : holding.costUnverifiedBasis === 'stored_snapshot' ? 'portfolio.holdings.snapshotShort' : 'portfolio.holdings.unverifiedShort')})</span></>
                    : holding.costReviewMessage ? t('research.positionPanel.inReview') : !nativeCostKnown || holding.avgPrice === null ? NA : nativePrice(holding.avgPrice)}
            </dd></div> : null}
            {holding.firstBuyDate ? <div className="flex items-baseline gap-1.5"><dt className="text-gray-500">{t('research.positionPanel.firstBuy')}</dt><dd className="font-medium tabular-nums text-gray-200">{formatDate(holding.firstBuyDate)}</dd></div> : null}
        </dl>
        {/* Comprar más o vender desde la ficha abre el alta con el símbolo ya
            elegido; antes había que ir a Cartera, abrir «Añadir inversión» y
            volver a buscar la empresa. */}
        <div className="flex flex-wrap gap-x-6">
            <Link className="inline-flex min-h-11 items-center text-sm text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href={addTransactionHref(holding.symbol)}>{t('research.positionPanel.recordTrade')}</Link>
            <Link className="inline-flex min-h-11 items-center text-sm text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href="/portfolio">{t('research.positionPanel.viewInPortfolio')}</Link>
        </div>
    </Panel>;
}
