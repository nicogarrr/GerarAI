'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Panel } from '@/components/ui/panel';
import { simulatePortfolioWhatIf, type PortfolioWhatIf } from '@/lib/actions/portfolio.actions';
import { whatIfDecimal, whatIfDefaultQuantity } from '@/lib/portfolio/what-if-decimal';
import { portfolioAsOf } from '@/lib/portfolio/cartera-canonical';
import { useFormat, useT } from '@/lib/i18n/client';
import { useWhatIfError } from './useWhatIfError';

/** Total canónico de Inicio/Cartera (misma lectura de la página) y fechas
 *  de su foto: la base contra la que se explica el total actual simulado. */
export type WhatIfCanonicalBase = {
    totalValue: number;
    baseCurrency: string;
    cash: number;
    cashAssets?: number | null;
    marginDebt?: number | null;
    cashAsOf?: string | null;
    positionsAsOf?: string | null;
};

export type WhatIfHolding = {
    symbol: string;
    /** Nombre de la empresa junto al ticker: «SAN» solo no dice qué es. */
    name?: string | null;
    quantity: number;
    currentPrice: number | null;
    nativeCurrency: string;
};

function pct(value: number | null | undefined, f: ReturnType<typeof useFormat>): string {
    if (value == null) return '—';
    return f.formatPercent(value, { fromRatio: true });
}

export default function WhatIfSimulator({ holdings, canonicalBase }: { holdings: WhatIfHolding[]; canonicalBase?: WhatIfCanonicalBase }) {
    const ti = useT();
    const f = useFormat();
    // Primera posición vendible: si la primera tiene cantidad nula/negativa
    // o con más decimales de los admitidos, el valor por defecto nacía
    // rechazado por el propio formulario.
    const initialHolding = holdings.find((h) => whatIfDefaultQuantity(h.quantity) !== '') ?? holdings[0];
    const [ticker, setTicker] = useState(initialHolding?.symbol ?? '');
    const [action, setAction] = useState<'sell' | 'contribute'>('sell');
    // Cantidad vacía al abrir: antes venía precargada TODA la posición y se
    // leía como una propuesta de venderla entera («vender 279 acciones»).
    // La cantidad la escribe la persona o la elige con los atajos %.
    const [quantity, setQuantity] = useState('');
    const [price, setPrice] = useState('');
    const [result, setResult] = useState<PortfolioWhatIf | null>(null);
    // Cambiar un valor no borra el resultado (sirve para comparar), pero lo
    // marca caducado: sin esto, la cifra vieja se leía como la del valor nuevo.
    const [resultStale, setResultStale] = useState(false);
    const { error, setError, errorId, fieldProps } = useWhatIfError<'quantity' | 'price'>();
    const priceHintId = useId();
    const priceProps = fieldProps('price', priceHintId);
    const [isSimulating, setIsSimulating] = useState(false);

    const selected = holdings.find((h) => h.symbol === ticker);

    function markEdited() {
        setError(null);
        setResultStale(true);
    }

    async function handleSimulate() {
        setError(null);
        setResult(null);
        setResultStale(false);
        const qty = whatIfDecimal(quantity, 6);
        if (!selected || qty === null || qty <= 0) {
            setError({ field: 'quantity', message: ti('portfolio.whatIf.invalidQuantity') });
            return;
        }
        // Si hay varios lotes, solo el motor conoce la política de agregación.
        if (action === 'sell' && qty > selected.quantity && holdings.filter((item) => item.symbol === ticker).length === 1) {
            setError({ field: 'quantity', message: ti('portfolio.whatIf.tooMany', { ticker }) });
            return;
        }
        const parsedPrice = price.trim() === '' ? null : whatIfDecimal(price, 6);
        if (price.trim() && (parsedPrice === null || parsedPrice <= 0)) {
            setError({ field: 'price', message: ti('portfolio.whatIf.invalidPrice') });
            return;
        }
        setIsSimulating(true);
        try {
            const out = await simulatePortfolioWhatIf({
                ticker,
                action,
                quantity: qty,
                price: parsedPrice,
            });
            setResult(out);
        } catch {
            setError({ message: ti('portfolio.whatIf.failed') });
        } finally {
            setIsSimulating(false);
        }
    }

    if (holdings.length === 0) {
        return (
            <Panel>
                <p>{ti('portfolio.whatIf.noHoldings')}</p>
                <Link href="/portfolio" className="mt-4 inline-flex min-h-12 items-center gap-2 text-base font-medium text-teal-300 hover:text-teal-200">
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    {ti('portfolio.whatIf.backToPortfolio')}
                </Link>
            </Panel>
        );
    }

    // La API admite nulos y enumera datos ausentes. Consultar también la
    // cobertura protege el resultado si el navegador y el motor se actualizan
    // en distinto momento y el motor aún envía un subtotal como total.
    const allCashGaps = [...new Set([
        ...(result?.current.cash_sin_datos ?? []),
        ...(result?.hypothetical.cash_sin_datos ?? []),
    ])];
    const cashFxGaps = allCashGaps.filter((entry) => entry !== 'modificacion_sin_precio');
    const cashOperationGap = allCashGaps.includes('modificacion_sin_precio');
    const allValuationGaps = [...new Set([
        ...(result?.current.valuation_sin_datos ?? []),
        ...(result?.current.missing_fx ?? []),
        ...(result?.hypothetical.valuation_sin_datos ?? []),
        ...(result?.hypothetical.missing_fx ?? []),
    ])];
    const totals = (item: PortfolioWhatIf['current'] | undefined) => {
        const cashGap = Boolean(item?.cash_sin_datos?.length);
        const valuationGap = Boolean(item?.valuation_sin_datos?.length || item?.missing_fx?.length);
        return {
            total: cashGap || valuationGap ? null : item?.total_value_base ?? null,
            cash: cashGap ? null : item?.cash_value_base ?? null,
        };
    };
    const currentTotals = totals(result?.current);
    const hypotheticalTotals = totals(result?.hypothetical);
    const showKnownPositions = allCashGaps.length > 0 || allValuationGaps.length > 0;

    const rows = result
        ? ([
              {
                  label: ti('portfolio.whatIf.totalValue'),
                  current: currentTotals.total,
                  hypo: hypotheticalTotals.total,
                  money: true,
              },
              {
                  label: ti('portfolio.whatIf.cashValue'),
                  current: currentTotals.cash,
                  hypo: hypotheticalTotals.cash,
                  money: true,
              },
              ...(showKnownPositions ? [{
                  label: ti('portfolio.whatIf.knownPositionsValue'),
                  current: result.current.positions_value_base ?? null,
                  hypo: result.hypothetical.positions_value_base ?? null,
                  money: true,
              }] : []),
              {
                  label: ti('portfolio.whatIf.top1'),
                  current: result.current.concentration.top_1,
                  hypo: result.hypothetical.concentration.top_1,
                  money: false,
              },
              {
                  label: ti('portfolio.whatIf.top5'),
                  current: result.current.concentration.top_5,
                  hypo: result.hypothetical.concentration.top_5,
                  money: false,
              },
              {
                  label: ti('portfolio.whatIf.herfindahl'),
                  current: result.current.concentration.herfindahl,
                  hypo: result.hypothetical.concentration.herfindahl,
                  money: false,
              },
              {
                  label: ti('portfolio.whatIf.annualDividend'),
                  current: result.current.dividend.annual_gross_base,
                  hypo: result.hypothetical.dividend.annual_gross_base,
                  money: true,
              },
          ] as const)
        : [];

    // Estimación en la divisa de la posición antes de simular: la cantidad
    // sola («279») no dice cuánto dinero es.
    const estimateQty = whatIfDecimal(quantity, 6);
    const estimatePrice = price.trim() === '' ? selected?.currentPrice ?? null : whatIfDecimal(price, 6);
    const estimate = estimateQty !== null && estimateQty > 0 && estimatePrice !== null && estimatePrice > 0
        ? { quantity: estimateQty, amount: estimateQty * estimatePrice }
        : null;

    return (
        <div className="min-w-0 space-y-6">
            <Panel className="min-w-0 p-4 sm:p-6" title={ti('portfolio.whatIf.openSimulator')} description={<><p>{ti('portfolio.whatIf.subtitle')}</p><p>{ti('portfolio.whatIf.disclaimer')}</p><p>{ti('portfolio.whatIf.notPersisted')}</p></>}>
                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.ticker')}</span>
                        <select
                            value={ticker}
                            onChange={(e) => { setTicker(e.target.value); setQuantity(''); markEdited(); }}
                            className="min-h-12 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100"
                        >
                            {holdings.map((h) => (
                                <option key={h.symbol} value={h.symbol}>
                                    {h.name ? `${h.name} (${h.symbol})` : h.symbol} — {f.formatNumber(h.quantity)} · {h.nativeCurrency}
                                </option>
                            ))}
                        </select>
                    </label>
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.action')}</span>
                        <select
                            value={action}
                            onChange={(e) => { setAction(e.target.value as 'sell' | 'contribute'); markEdited(); }}
                            className="min-h-12 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100"
                        >
                            <option value="sell">{ti('portfolio.whatIf.sell')}</option>
                            <option value="contribute">{ti('portfolio.whatIf.contribute')}</option>
                        </select>
                    </label>
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.quantity')}</span>
                        <Input
                            type="text"
                            inputMode="decimal"
                            {...fieldProps('quantity')}
                            className="min-h-12 text-base"
                            value={quantity}
                            onChange={(e) => { setQuantity(e.target.value); markEdited(); }}
                            placeholder={ti('portfolio.whatIf.quantityPlaceholder')}
                        />
                    </label>
                    <div className="block text-sm">
                        <label htmlFor={priceProps.id} className="mb-1 block font-medium">
                            {ti('portfolio.whatIf.price')} ({ti('portfolio.whatIf.priceOptional')})
                        </label>
                        <Input
                            type="text"
                            inputMode="decimal"
                            {...priceProps}
                            className="min-h-12 text-base"
                            value={price}
                            onChange={(e) => { setPrice(e.target.value); markEdited(); }}
                            placeholder={ti('portfolio.whatIf.pricePlaceholder')}
                        />
                        <span id={priceHintId} className="mt-1 block text-xs text-gray-400">
                            {action === 'sell' ? ti('portfolio.whatIf.priceHintSell') : ti('portfolio.whatIf.priceHintContribute')}
                        </span>
                    </div>
                </div>
                {selected ? (
                    <p className="mt-4 text-base leading-relaxed text-gray-200">
                        {ti(action === 'sell' ? 'portfolio.whatIf.youHold' : 'portfolio.whatIf.youHoldContribute', {
                            quantity: f.formatNumber(selected.quantity),
                            name: selected.name ?? selected.symbol,
                            ticker: selected.symbol,
                        })}
                    </p>
                ) : null}
                {action === 'sell' && selected && selected.quantity > 0 ? (
                    <div className="mt-3 flex flex-wrap items-center gap-2" role="group" aria-label={ti('portfolio.whatIf.quickSell')}>
                        {[25, 50, 100].map((percent) => (
                            <button
                                key={percent}
                                type="button"
                                onClick={() => { setQuantity(whatIfDefaultQuantity((selected.quantity * percent) / 100)); markEdited(); }}
                                className="min-h-12 rounded-xl border border-gray-600 px-4 py-2 text-base font-medium text-gray-100 transition-colors hover:border-teal-500/60 hover:bg-teal-400/10"
                            >
                                {percent === 100 ? ti('portfolio.whatIf.sellAll') : ti('portfolio.whatIf.sellPercent', { percent })}
                            </button>
                        ))}
                    </div>
                ) : null}
                {estimate ? (
                    <p className="mt-3 text-base font-medium text-gray-100" role="status">
                        {ti(action === 'sell' ? 'portfolio.whatIf.estimateSell' : 'portfolio.whatIf.estimateContribute', {
                            quantity: f.formatNumber(estimate.quantity),
                            amount: f.formatMoney(estimate.amount, selected?.nativeCurrency ?? 'EUR'),
                        })}
                    </p>
                ) : null}
                <div className="mt-4">
                    <Button className="min-h-12 px-6 text-base" onClick={handleSimulate} disabled={isSimulating}>
                        {isSimulating ? ti('portfolio.whatIf.simulating') : ti('portfolio.whatIf.simulate')}
                    </Button>
                </div>
                {error && (
                    <p id={errorId} role="alert" className="mt-3 text-sm text-red-300">
                        {error.message}
                    </p>
                )}
            </Panel>

            {result && (
                <Panel className="min-w-0 p-4 sm:p-6" title={ti('portfolio.whatIf.results')}>
                    {resultStale && (
                        <p role="status" className="mb-3 rounded-lg border border-gray-700/70 bg-gray-800/30 p-3 text-sm text-gray-300">
                            {ti('portfolio.whatIf.staleResult')}
                        </p>
                    )}
                    {canonicalBase && currentTotals.total != null ? (() => {
                        // Coherencia con Inicio: el total actual simulado se
                        // compara con el canónico de la misma foto; si la
                        // foto cambió entre cargar y simular, la diferencia
                        // se explica en vez de dejar dos totales mudos.
                        const asOf = portfolioAsOf(canonicalBase);
                        const difference = currentTotals.total - canonicalBase.totalValue;
                        return (
                            <p className="mb-3 text-sm text-gray-400" data-testid="whatif-canonical-base">
                                {ti('portfolio.whatIf.canonicalBase', {
                                    total: f.formatMoney(canonicalBase.totalValue, canonicalBase.baseCurrency),
                                })}{' '}
                                {asOf.kind === 'mixed'
                                    ? ti('portfolio.summary.cashPositionsAsOf', { cash: f.formatDate(asOf.cash), positions: f.formatDate(asOf.positions) })
                                    : asOf.kind === 'single'
                                        ? ti('portfolio.summary.asOfSingle', { date: f.formatDate(asOf.date) })
                                        : asOf.kind === 'cash-undated'
                                            ? ti('portfolio.summary.cashUndatedPositions', { positions: f.formatDate(asOf.positions) })
                                            : asOf.kind === 'positions-undated'
                                                ? ti('portfolio.summary.positionsUndatedCash', { cash: f.formatDate(asOf.cash) })
                                                : ti('portfolio.summary.asOfUndated')}{' '}
                                {Math.abs(difference) <= 0.01
                                    ? ti('portfolio.whatIf.baseMatches')
                                    : ti('portfolio.whatIf.baseDiffers', {
                                        current: f.formatMoney(currentTotals.total, result.base_currency),
                                        difference: f.formatMoney(difference, result.base_currency, { signDisplay: 'always' }),
                                    })}
                            </p>
                        );
                    })() : null}
                    {showKnownPositions && (
                        <div role="status" aria-label={ti('portfolio.whatIf.noData')} className="mb-3 rounded-lg border border-amber-400/30 bg-amber-400/5 p-3 text-sm text-amber-100">
                            <ul className="space-y-1">
                                {cashFxGaps.length > 0 && (
                                    <li>{ti('portfolio.whatIf.cashFxUnavailable', { currencies: cashFxGaps.join(', ') })}</li>
                                )}
                                {cashOperationGap && <li>{ti('portfolio.whatIf.cashOperationUnavailable')}</li>}
                                {allValuationGaps.length > 0 && (
                                    <li>{ti('portfolio.whatIf.valuationNoData')} ({allValuationGaps.join(', ')})</li>
                                )}
                            </ul>
                        </div>
                    )}
                    <div className="max-w-full overflow-x-auto [overscroll-behavior-x:contain]">
                    <table className="w-full min-w-[19rem] text-base">
                        <thead>
                            <tr className="border-b border-gray-700 text-left">
                                <th scope="col" className="py-3 pr-3 font-medium" />
                                <th scope="col" className="py-3 pr-3 font-medium">{ti('portfolio.whatIf.current')}</th>
                                <th scope="col" className="py-3 font-medium">{ti('portfolio.whatIf.hypothetical')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.label} className="border-b border-gray-800">
                                    <td className="py-3 pr-3 text-gray-200">{row.label}</td>
                                    <td className="py-3 pr-3">
                                        {row.current == null
                                            ? ti('portfolio.whatIf.noData')
                                            : row.money
                                              ? f.formatMoney(row.current, result.base_currency)
                                              : pct(row.current, f)}
                                    </td>
                                    <td className="py-3">
                                        {row.hypo == null
                                            ? ti('portfolio.whatIf.noData')
                                            : row.money
                                              ? f.formatMoney(row.hypo, result.base_currency)
                                              : pct(row.hypo, f)}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    </div>
                    {result.hypothetical.dividend.sin_datos.length > 0 && (
                        <p className="mt-2 text-sm text-gray-400">
                            {ti('portfolio.whatIf.dividendNoData')} ({result.hypothetical.dividend.sin_datos.join(', ')})
                        </p>
                    )}
                    <p className="mt-4 text-xs text-gray-400">{ti('portfolio.whatIf.limits')}</p>
                </Panel>
            )}
        </div>
    );
}
