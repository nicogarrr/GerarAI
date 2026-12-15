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
    const [quantity, setQuantity] = useState(initialHolding ? whatIfDefaultQuantity(initialHolding.quantity) : '');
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
                <Link href="/portfolio" className="mt-4 inline-flex items-center gap-2 text-sm text-teal-300 hover:text-teal-200">
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    {ti('portfolio.whatIf.backToPortfolio')}
                </Link>
            </Panel>
        );
    }

    const rows = result
        ? ([
              {
                  label: ti('portfolio.whatIf.totalValue'),
                  current: result.current.total_value_base,
                  hypo: result.hypothetical.total_value_base,
                  money: true,
              },
              {
                  label: ti('portfolio.whatIf.cashValue'),
                  current: result.current.cash_value_base ?? null,
                  hypo: result.hypothetical.cash_value_base ?? null,
                  money: true,
              },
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

    return (
        <div className="space-y-6">
            <Panel title={ti('portfolio.whatIf.openSimulator')}>
                <p className="text-sm text-gray-300">{ti('portfolio.whatIf.subtitle')}</p>
                <p className="mt-2 text-sm text-gray-400">{ti('portfolio.whatIf.disclaimer')}</p>
                <p className="mt-2 text-sm font-medium text-gray-400">{ti('portfolio.whatIf.notPersisted')}</p>
                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.ticker')}</span>
                        <select
                            value={ticker}
                            onChange={(e) => { setTicker(e.target.value); const next = holdings.find((h) => h.symbol === e.target.value); setQuantity(next ? whatIfDefaultQuantity(next.quantity) : ''); markEdited(); }}
                            className="min-h-11 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100 sm:text-sm"
                        >
                            {holdings.map((h) => (
                                <option key={h.symbol} value={h.symbol}>
                                    {h.symbol} — {f.formatNumber(h.quantity)} · {h.nativeCurrency}
                                </option>
                            ))}
                        </select>
                    </label>
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.action')}</span>
                        <select
                            value={action}
                            onChange={(e) => { setAction(e.target.value as 'sell' | 'contribute'); markEdited(); }}
                            className="min-h-11 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100 sm:text-sm"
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
                            className="min-h-11"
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
                            className="min-h-11"
                            value={price}
                            onChange={(e) => { setPrice(e.target.value); markEdited(); }}
                            placeholder={ti('portfolio.whatIf.pricePlaceholder')}
                        />
                        <span id={priceHintId} className="mt-1 block text-xs text-gray-400">
                            {action === 'sell' ? ti('portfolio.whatIf.priceHintSell') : ti('portfolio.whatIf.priceHintContribute')}
                        </span>
                    </div>
                </div>
                <div className="mt-4">
                    <Button onClick={handleSimulate} disabled={isSimulating}>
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
                <Panel title={ti('portfolio.whatIf.results')}>
                    {resultStale && (
                        <p role="status" className="mb-3 rounded-lg border border-gray-700/70 bg-gray-800/30 p-3 text-sm text-gray-300">
                            {ti('portfolio.whatIf.staleResult')}
                        </p>
                    )}
                    {canonicalBase && result.current.total_value_base != null ? (() => {
                        // Coherencia con Inicio: el total actual simulado se
                        // compara con el canónico de la misma foto; si la
                        // foto cambió entre cargar y simular, la diferencia
                        // se explica en vez de dejar dos totales mudos.
                        const asOf = portfolioAsOf(canonicalBase);
                        const difference = result.current.total_value_base - canonicalBase.totalValue;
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
                                        current: f.formatMoney(result.current.total_value_base, result.base_currency),
                                        difference: f.formatMoney(difference, result.base_currency, { signDisplay: 'always' }),
                                    })}
                            </p>
                        );
                    })() : null}
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="border-b border-gray-700 text-left">
                                <th scope="col" className="py-2 pr-2 font-medium" />
                                <th scope="col" className="py-2 pr-2 font-medium">{ti('portfolio.whatIf.current')}</th>
                                <th scope="col" className="py-2 font-medium">{ti('portfolio.whatIf.hypothetical')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.label} className="border-b border-gray-800">
                                    <td className="py-2 pr-2 text-gray-300">{row.label}</td>
                                    <td className="py-2 pr-2">
                                        {row.current == null
                                            ? ti('portfolio.whatIf.noData')
                                            : row.money
                                              ? f.formatMoney(row.current, result.base_currency)
                                              : pct(row.current, f)}
                                    </td>
                                    <td className="py-2">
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
                    {result.hypothetical.valuation_sin_datos.length > 0 && (
                        <p className="mt-3 text-sm text-gray-400">
                            {ti('portfolio.whatIf.valuationNoData')} ({result.hypothetical.valuation_sin_datos.join(', ')})
                        </p>
                    )}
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
