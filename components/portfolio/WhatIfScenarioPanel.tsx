'use client';

import { useId, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Panel } from '@/components/ui/panel';
import {
    simulatePortfolioWhatIfScenario,
    type PortfolioWhatIfScenario,
} from '@/lib/actions/portfolio.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { whatIfDecimal } from '@/lib/portfolio/what-if-decimal';
import type { WhatIfHolding } from '@/components/portfolio/WhatIfSimulator';
import { useWhatIfError } from './useWhatIfError';

type ScenarioKind = 'currency' | 'concentration' | 'rates';

/**
 * Choques de riesgo con atribución por posición (divisa, concentración,
 * tipos), junto al simulador de vender/aportar y sin persistir nada.
 * Muestra qué posiciones explican el impacto, cuáles quedan sin datos y
 * qué supuesto se usó; las contribuciones suman el total al céntimo.
 */
export default function WhatIfScenarioPanel({ holdings, baseCurrency }: { holdings: WhatIfHolding[]; baseCurrency: string }) {
    if (holdings.length === 0) return null;
    // Es exposición a la divisa mayor (GBp/GBX → GBP), no conversión de precios.
    const base = chartPriceUnit(baseCurrency?.trim().toUpperCase())?.currency;
    const currencies = [...new Set(holdings
        .map((h) => chartPriceUnit(h.nativeCurrency?.trim().toUpperCase())?.currency)
        .filter((code): code is string => !!base && !!code && code !== base))].sort();
    return <ScenarioInputs key={[base, ...currencies].join(':')} currencies={currencies} />;
}

function ScenarioInputs({ currencies }: { currencies: string[] }) {
    const ti = useT();
    const f = useFormat();
    const [kind, setKind] = useState<ScenarioKind>(currencies.length ? 'currency' : 'concentration');
    const [currency, setCurrency] = useState(currencies[0] ?? '');
    const [shock, setShock] = useState(currencies.length ? '-10' : '-30');
    const [result, setResult] = useState<PortfolioWhatIfScenario | null>(null);
    // Igual que el simulador de jugada: cambiar el choque marca el
    // resultado caducado en vez de dejarlo pasar por el nuevo.
    const [resultStale, setResultStale] = useState(false);
    const { error, setError, errorId, fieldProps } = useWhatIfError<'shock'>();
    const shockHintId = useId();
    const shockProps = fieldProps('shock', shockHintId);
    const [isRunning, setIsRunning] = useState(false);

    const complete = result?.coverage.complete && result.coverage.sin_datos.length === 0;

    function markEdited() {
        setError(null);
        setResultStale(true);
    }

    async function handleRun() {
        setError(null);
        setResult(null);
        setResultStale(false);
        const value = whatIfDecimal(shock, 4);
        // Mismos extremos que portfolio_scenario._validate; no se envía un choque nulo.
        if (value === null || value === 0
            || (kind === 'currency' && (!currency || value <= -100 || value > 200))
            || (kind === 'concentration' && (value <= -100 || value >= 0))
            || (kind === 'rates' && Math.abs(value) > 10)) {
            const message = kind === 'rates' ? ti('portfolio.whatIf.scenario.rangeRates')
                : kind === 'concentration' ? ti('portfolio.whatIf.scenario.rangeConcentration')
                    : ti('portfolio.whatIf.scenario.rangeCurrency');
            setError({ field: 'shock', message });
            return;
        }
        setIsRunning(true);
        try {
            const out = await simulatePortfolioWhatIfScenario({
                kind,
                shockPct: kind === 'rates' ? null : value,
                currency: kind === 'currency' ? currency : null,
                shockPp: kind === 'rates' ? value : null,
            });
            setResult(out);
        } catch {
            setError({ message: ti('portfolio.whatIf.scenario.failed') });
        } finally {
            setIsRunning(false);
        }
    }

    const money = (value: number | null | undefined) =>
        value == null || !result ? ti('portfolio.whatIf.noData') : f.formatMoney(value, result.base_currency);
    const pct = (value: number | null | undefined) =>
        value == null ? '—' : f.formatPercent(value, { fromRatio: true });

    return (
        <Panel className="min-w-0 p-4 sm:p-6" title={ti('portfolio.whatIf.scenario.title')}>
            <p className="text-sm text-gray-300">{ti('portfolio.whatIf.scenario.subtitle')}</p>
            <div className="mt-4 grid min-w-0 gap-4 sm:grid-cols-3">
                <label className="block text-sm">
                    <span className="mb-1 block font-medium">{ti('portfolio.whatIf.scenario.kind')}</span>
                    <select
                        value={kind}
                        onChange={(e) => {
                            const next = e.target.value as ScenarioKind;
                            setKind(next);
                            setShock(next === 'concentration' ? '-30' : next === 'rates' ? '1' : '-10');
                            markEdited();
                        }}
                        className="min-h-11 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100 sm:text-sm"
                    >
                        <option value="currency" disabled={!currencies.length}>{ti('portfolio.whatIf.scenario.kindCurrency')}</option>
                        <option value="concentration">{ti('portfolio.whatIf.scenario.kindConcentration')}</option>
                        <option value="rates">{ti('portfolio.whatIf.scenario.kindRates')}</option>
                    </select>
                </label>
                {kind === 'currency' && (
                    <label className="block text-sm">
                        <span className="mb-1 block font-medium">{ti('portfolio.whatIf.scenario.currency')}</span>
                        <select
                            value={currency}
                            onChange={(e) => { setCurrency(e.target.value); markEdited(); }}
                            className="min-h-11 w-full rounded-md border border-gray-600 bg-gray-800 px-3 py-2 text-base text-gray-100 sm:text-sm"
                        >
                            {currencies.map((c) => (
                                <option key={c} value={c}>{c}</option>
                            ))}
                        </select>
                    </label>
                )}
                <div className="block text-sm">
                    <label htmlFor={shockProps.id} className="mb-1 block font-medium">
                        {kind === 'rates'
                            ? ti('portfolio.whatIf.scenario.shockPp')
                            : ti('portfolio.whatIf.scenario.shockPct')}
                    </label>
                    <Input
                        type="text"
                        inputMode="decimal"
                        {...shockProps}
                        className="min-h-11"
                        value={shock}
                        onChange={(e) => { setShock(e.target.value); markEdited(); }}
                    />
                    <span id={shockHintId} className="mt-1 block text-xs text-gray-400">
                        {kind === 'currency' && ti('portfolio.whatIf.scenario.hintCurrency')}
                        {kind === 'concentration' && ti('portfolio.whatIf.scenario.hintConcentration')}
                        {kind === 'rates' && ti('portfolio.whatIf.scenario.hintRates')}
                    </span>
                </div>
            </div>
            <div className="mt-4">
                <Button onClick={handleRun} disabled={isRunning}>
                    {isRunning ? ti('portfolio.whatIf.simulating') : ti('portfolio.whatIf.scenario.run')}
                </Button>
            </div>
            {error && (
                <p id={errorId} role="alert" className="mt-3 text-sm text-red-300">{error.message}</p>
            )}

            {result && (
                <div className="mt-6 space-y-4">
                    {resultStale && (
                        <p role="status" className="rounded-lg border border-gray-700/70 bg-gray-800/30 p-3 text-sm text-gray-300">
                            {ti('portfolio.whatIf.staleResult')}
                        </p>
                    )}
                    <dl className="grid min-w-0 gap-3 text-sm sm:grid-cols-3">
                        <div>
                            <dt className="text-gray-400">{ti('portfolio.whatIf.scenario.baseTotal')}</dt>
                            <dd className="font-medium">{money(result.base_total_known_base)}</dd>
                        </div>
                        <div>
                            <dt className="text-gray-400">{ti('portfolio.whatIf.scenario.totalImpact')}</dt>
                            <dd className="font-medium">
                                {!complete || result.total_impact_base == null
                                    ? ti('portfolio.whatIf.noData')
                                    : `${money(result.total_impact_base)} (${pct(result.total_impact_pct)})`}
                            </dd>
                        </div>
                        <div>
                            <dt className="text-gray-400">{ti('portfolio.whatIf.scenario.coverage')}</dt>
                            <dd className="font-medium">
                                {pct(result.coverage.pct_of_known_value)} ·{' '}
                                {result.coverage.estimable_positions}/{result.coverage.total_positions}
                            </dd>
                        </div>
                    </dl>
                    <p className="text-xs text-gray-400">{ti('portfolio.whatIf.scenario.coverageNote')}</p>
                    {result.subject_ticker && (
                        <p className="text-sm text-gray-300">
                            {ti('portfolio.whatIf.scenario.subject', { ticker: result.subject_ticker })}
                        </p>
                    )}
                    <div className="scroll-affordance-x max-w-full overflow-x-auto [overscroll-behavior-x:contain]" role="region" tabIndex={0} aria-label={ti('portfolio.whatIf.results')}>
                        <table className="w-full min-w-[480px] text-sm">
                            <thead>
                                <tr className="border-b border-gray-700 text-left">
                                    <th scope="col" className="py-2 pr-2 font-medium">{ti('portfolio.whatIf.ticker')}</th>
                                    <th scope="col" className="py-2 pr-2 font-medium">{ti('portfolio.whatIf.scenario.weight')}</th>
                                    <th scope="col" className="py-2 pr-2 font-medium">{ti('portfolio.whatIf.scenario.impact')}</th>
                                    <th scope="col" className="py-2 font-medium">{ti('portfolio.whatIf.scenario.impactPct')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {result.contributions.map((c, i) => (
                                    <tr key={`${c.ticker}-${c.currency}-${i}`} className="border-b border-gray-800">
                                        <td className="py-2 pr-2">
                                            {c.ticker} <span className="text-gray-500">{c.currency}</span>
                                        </td>
                                        <td className="py-2 pr-2">{pct(c.weight)}</td>
                                        <td className="py-2 pr-2">
                                            {c.estimable ? money(c.impact_base) : ti('portfolio.whatIf.noData')}
                                        </td>
                                        <td className="py-2">{c.estimable ? pct(c.impact_pct_of_portfolio) : '—'}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    {result.coverage.sin_datos.length > 0 && (
                        <p className="text-sm text-gray-400">
                            {ti('portfolio.whatIf.scenario.sinDatos')} ({result.coverage.sin_datos.join(', ')})
                        </p>
                    )}
                    {!complete && result.reconciliation.sum_contributions_base != null && (
                        <p className="text-sm text-gray-400">
                            {ti('portfolio.whatIf.scenario.partialImpact', { sum: money(result.reconciliation.sum_contributions_base) })}
                        </p>
                    )}
                    {complete && result.reconciliation.difference_base != null && (
                        <p className="text-xs text-gray-400">
                            {ti('portfolio.whatIf.scenario.reconciliation', {
                                sum: money(result.reconciliation.sum_contributions_base),
                                total: money(result.reconciliation.total_impact_base),
                            })}
                        </p>
                    )}
                    <ul className="list-disc space-y-1 pl-5 text-xs text-gray-400">
                        {result.assumptions.map((a) => (
                            <li key={a}>{a}</li>
                        ))}
                    </ul>
                </div>
            )}
        </Panel>
    );
}
