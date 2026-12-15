'use client';

import { useState, useTransition } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { sourceDisplay } from '@/lib/research/source-display';
import { etiquetaSector, etiquetaValor } from '@/lib/labels';
import { InfoTip } from '@/components/ui/info-tip';
import {
    getPortfolioWealth,
    type PortfolioWealth as PortfolioWealthData,
} from '@/lib/actions/portfolio.actions';

const SCENARIO_KEYS: Record<string, string> = {
    base: 'portfolio.wealth.scenarioBase',
    dividendos_menos_25: 'portfolio.wealth.scenarioDiv25',
    dividendos_menos_50: 'portfolio.wealth.scenarioDiv50',
    dividendos_menos_50_tipos_menos_200pb: 'portfolio.wealth.scenarioDiv50Rates',
    sin_dividendos: 'portfolio.wealth.scenarioNoDiv',
};

export default function PortfolioWealth({ initial }: { initial: PortfolioWealthData }) {
    const ti = useT();
    const f = useFormat();
    const [data, setData] = useState(initial);
    const [feeFixed, setFeeFixed] = useState('0');
    const [feeBps, setFeeBps] = useState('0');
    const [minTrade, setMinTrade] = useState('0');
    const [reserve, setReserve] = useState('0');
    const [pending, startTransition] = useTransition();
    const [error, setError] = useState<string | null>(null);

    const base = data.base_currency;
    // Sin dato: guion discreto, nunca «N/D» en grande ni un 0 inventado.
    const money = (value: number | null | undefined, currency = base) =>
        value === null || value === undefined ? '—' : f.formatMoney(value, currency);
    // El backend entrega los *_pct ya en unidades de porcentaje
    // (liquidity_pct = caja / neto * 100, top_1_weight_pct = peso * 100):
    // formatPercent por defecto espera una razón 0-1 y volvía a multiplicar
    // por 100 (liquidez 3,51 % -> «351 %», mayor peso 96,14 % -> «9614 %»).
    const pct = (value: number | null | undefined) =>
        value === null || value === undefined
            ? '—'
            : f.formatPercent(value, { digits: 1, fromRatio: false });

    const recalculate = () => {
        const rawParameters = { feeFixedBase: feeFixed, feeBps, minTradeBase: minTrade, cashReservePct: reserve };
        const labels = {
            feeFixedBase: ti('portfolio.wealth.feeFixed'),
            feeBps: ti('portfolio.wealth.feeBps'),
            minTradeBase: ti('portfolio.wealth.minTrade'),
            cashReservePct: ti('portfolio.wealth.reserve'),
        };
        const rebalance: Partial<Record<keyof typeof rawParameters, number>> = {};
        for (const key of Object.keys(rawParameters) as (keyof typeof rawParameters)[]) {
            const value = f.parseLocalizedNumber(rawParameters[key]);
            const cap = { feeFixedBase: 10000, feeBps: 1000, minTradeBase: 1000000, cashReservePct: 100 }[key];
            if (value === null || !Number.isFinite(value) || value < 0 || value > cap) {
                setError(ti('portfolio.wealth.invalidRebalanceNumber', { field: labels[key] }));
                return;
            }
            rebalance[key] = value;
        }
        startTransition(async () => {
            try {
                setError(null);
                setData(await getPortfolioWealth(rebalance));
            } catch {
                setError(ti('portfolio.wealth.loadError'));
            }
        });
    };

    const wealth = data.wealth;
    const allCards: [string, string, boolean?][] = [
        [ti('portfolio.wealth.netWorth'), money(wealth.net_worth_base), true],
        // Solo si hay patrimonio manual declarado y convertido entero:
        // sin partidas no se inventa un total personal.
        ...(wealth.personal_net_worth_base != null
            ? [[ti('portfolio.wealth.personalNetWorth'), money(wealth.personal_net_worth_base), true] as [string, string, boolean],
               [ti('portfolio.wealth.manualNet'), money(wealth.manual_net_base), true] as [string, string, boolean]]
            : []),
        [ti('portfolio.wealth.equity'), money(wealth.equity_base), true],
        [ti('portfolio.wealth.cash'), money(wealth.cash_assets_base), true],
        [ti('portfolio.wealth.debt'), money(wealth.margin_debt_base), true],
        [ti('portfolio.wealth.liquidity'), pct(wealth.liquidity_pct)],
        [ti('portfolio.wealth.top1'), pct(wealth.concentration.top_1_weight_pct)],
        [ti('portfolio.wealth.top5'), pct(wealth.concentration.top_5_weight_pct)],
        [
            ti('portfolio.wealth.effective'),
            wealth.concentration.effective_positions === null
                ? '—'
                : f.formatNumber(wealth.concentration.effective_positions, { maximumFractionDigits: 1 }),
        ],
    ];
    // Tarjeta sin dato fuera: un guion ocupando tarjeta es ruido, no información.
    const cards = allCards.filter(([, value]) => value !== '—');

    // Fechas del total por RANGO: comparar solo la foto más antigua de
    // caja y posiciones escondía la mezcla cuando ambos mínimos
    // coincidían pero alguna fila era de otro día (caja 02/12 y 15/12,
    // posiciones 02/12). Hay mezcla si el conjunto de fechas no es una
    // única fecha común; se enseñan los rangos que la componen.
    const cashDates = [wealth.cash_as_of_oldest, wealth.cash_as_of_newest].filter(Boolean) as string[];
    const positionDates = [wealth.positions_as_of_oldest, wealth.positions_as_of_newest].filter(Boolean) as string[];
    const datesMixed = new Set([...cashDates, ...positionDates]).size > 1;
    const dateRange = (dates: string[]) => dates.length === 0
        ? '—'
        : dates[0] === dates[dates.length - 1]
            ? f.formatDate(dates[0])
            : `${f.formatDate(dates[0])}–${f.formatDate(dates[dates.length - 1])}`;

    // La etiqueta del desglose es un código del backend según la dimensión:
    // fuente de posición (ibkr_flex), sector (SIN_DATOS incluido) o divisa.
    const breakdown = (title: string, rows: typeof wealth.by_broker, label: (value: string) => string = (value) => value) => (
        <div className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4">
            <h3 className="mb-2 text-sm font-semibold text-gray-200">{title}</h3>
            <ul className="space-y-1 text-sm text-gray-300">
                {rows.map((row) => (
                    <li className="flex justify-between gap-3" key={row.label}>
                        <span className="truncate">{label(row.label)}</span>
                        <span className="whitespace-nowrap"><span data-private-amount>{money(row.value_base)}</span> · {pct(row.weight_pct)}</span>
                    </li>
                ))}
            </ul>
        </div>
    );

    const input = (label: string, value: string, set: (v: string) => void) => (
        <label className="flex flex-col gap-1 text-xs text-gray-400">
            {label}
            <input
                className="min-h-[44px] w-28 rounded border border-gray-700 bg-gray-900 px-2 text-base text-gray-100 sm:text-sm"
                inputMode="decimal"
                onChange={(event) => set(event.target.value)}
                type="text"
                value={value}
            />
        </label>
    );

    return (
        <div className="space-y-6">
            {!wealth.complete ? (
                <p className="text-sm text-gray-400" role="status">
                    {ti('portfolio.wealth.partial')}
                </p>
            ) : null}
            {error ? (
                <p className="rounded-lg border border-red-900/70 bg-red-950/20 p-3 text-sm text-red-200" role="alert">{error}</p>
            ) : null}

            <section aria-label={ti('portfolio.wealth.title')}>
                <div className="mb-1 flex justify-end"><InfoTip label={ti('portfolio.wealth.title')}><p>{wealth.note}</p><p>{data.disclaimer}</p></InfoTip></div>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                    {cards.map(([label, value, isAmount]) => (
                        <div className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4" key={label}>
                            <div className="text-xs uppercase tracking-wide text-gray-500">{label}</div>
                            <div data-private-amount={isAmount ? '' : undefined} className="mt-1 text-lg font-semibold text-gray-100">{value}</div>
                        </div>
                    ))}
                </div>
                {datesMixed ? (
                    <p className="mt-1 text-xs text-gray-400" data-testid="wealth-cash-positions-as-of">
                        {ti('portfolio.wealth.cashPositionsRangeAsOf', {
                            cash: dateRange(cashDates),
                            positions: dateRange(positionDates),
                        })}
                    </p>
                ) : null}
                {wealth.multi_broker_tickers.length ? (
                    <p className="mt-1 text-xs text-gray-400">
                        {ti('portfolio.wealth.multiBroker')}: {wealth.multi_broker_tickers.join(', ')}
                    </p>
                ) : null}
            </section>

            <section className="grid gap-3 lg:grid-cols-3">
                {breakdown(ti('portfolio.wealth.byBroker'), wealth.by_broker, (value) => sourceDisplay(value, ti))}
                {breakdown(ti('portfolio.wealth.byCurrency'), wealth.by_currency)}
                {breakdown(ti('portfolio.wealth.bySector'), wealth.by_sector, (value) => value === 'SIN_DATOS' ? ti('portfolio.wealth.sinDatos') : etiquetaSector(value, f.locale))}
            </section>

            <section>
                <h3 className="mb-2 text-base font-semibold text-gray-100">{ti('portfolio.wealth.consolidated')}</h3>
                <div className="overflow-x-auto rounded-xl border border-gray-800">
                    <table className="w-full min-w-[640px] text-left text-sm">
                        <thead className="bg-gray-900/60 text-xs uppercase text-gray-500">
                            <tr>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.ticker')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.quantity')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.value')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.weight')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.unrealized')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.sources')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.consolidated_positions.map((position) => (
                                <tr className="border-t border-gray-800 text-gray-300" key={position.ticker}>
                                    <td className="px-3 py-2 font-medium text-gray-100">{position.ticker}</td>
                                    <td data-private-amount className="px-3 py-2">{position.quantity === null ? '—' : f.formatNumber(position.quantity, { maximumFractionDigits: 4 })}</td>
                                    <td data-private-amount className="px-3 py-2">{money(position.value_base)}</td>
                                    <td className="px-3 py-2">{pct(position.weight_pct)}</td>
                                    {/* Sin coste verificado: guion discreto, como en Cartera; con coste, G/P y su % sobre el coste. */}
                                    <td data-private-amount className="px-3 py-2">
                                        {position.unrealized_base === null
                                            ? '—'
                                            : `${money(position.unrealized_base)}${position.unrealized_pct === null ? '' : ` (${pct(position.unrealized_pct)})`}`}
                                    </td>
                                    <td data-private-amount className="px-3 py-2 text-xs">
                                        {position.brokers.map((b) => `${sourceDisplay(b.source, ti)}${b.portfolio_name ? ` (${b.portfolio_name})` : ''}: ${money(b.value_base)}`).join(' · ')}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                {data.consolidated_positions.some((position) => position.unrealized_base === null) ? (
                    <p className="mt-2 text-xs text-gray-400">{ti('portfolio.wealth.unrealizedNd')}</p>
                ) : null}
                {data.excluded_positions.length ? (
                    <p className="mt-2 text-xs text-gray-400">
                        {ti('portfolio.wealth.excluded')}:{' '}
                        {data.excluded_positions.map((e) => `${e.ticker} (${sourceDisplay(e.source, ti)}, ${e.reason === 'valoracion_en_suspenso' ? ti('portfolio.wealth.excludedReasonHold') : e.reason === 'sin_tipo_de_cambio_o_valor_base' ? ti('portfolio.wealth.excludedReasonNoFx') : etiquetaValor(e.reason, f.locale)})`).join(', ')}
                    </p>
                ) : null}
            </section>

            <section>
                <h3 className="mb-2 flex items-center gap-1 text-base font-semibold text-gray-100">{ti('portfolio.wealth.rebalance')}{data.rebalance.note ? <InfoTip label={ti('portfolio.wealth.rebalance')}><p>{data.rebalance.note}</p></InfoTip> : null}</h3>
                <div className="mb-3 flex flex-wrap items-end gap-3">
                    {input(ti('portfolio.wealth.feeFixed'), feeFixed, setFeeFixed)}
                    {input(ti('portfolio.wealth.feeBps'), feeBps, setFeeBps)}
                    {input(ti('portfolio.wealth.minTrade'), minTrade, setMinTrade)}
                    {input(ti('portfolio.wealth.reserve'), reserve, setReserve)}
                    <button
                        className="min-h-[44px] rounded bg-teal-700 px-4 text-sm font-medium text-white disabled:opacity-50"
                        disabled={pending}
                        onClick={recalculate}
                        type="button"
                    >
                        {ti('portfolio.wealth.recalculate')}
                    </button>
                </div>
                {data.rebalance.status === 'sin_objetivos' ? (
                    <p className="text-sm text-gray-400">{ti('portfolio.wealth.noTargets')}</p>
                ) : (
                    <>
                        <div className="overflow-x-auto rounded-xl border border-gray-800">
                            <table className="w-full min-w-[640px] text-left text-sm">
                                <thead className="bg-gray-900/60 text-xs uppercase text-gray-500">
                                    <tr>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.action')}</th>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.ticker')}</th>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.amount')}</th>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.fee')}</th>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.tax')}</th>
                                        <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.days')}</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {data.rebalance.trades.map((trade, index) => (
                                        <tr className="border-t border-gray-800 text-gray-300" key={`${trade.ticker}-${index}`}>
                                            <td className="px-3 py-2">{trade.action === 'sell' ? ti('portfolio.wealth.sell') : ti('portfolio.wealth.buy')}</td>
                                            <td className="px-3 py-2 font-medium text-gray-100">{trade.ticker}</td>
                                            <td className="px-3 py-2">{money(trade.amount_base)}</td>
                                            <td className="px-3 py-2">{money(trade.fee_base)}</td>
                                            <td className="px-3 py-2">{money(trade.estimated_tax_base)}</td>
                                            <td className="px-3 py-2">
                                                {trade.estimated_days_to_trade === null
                                                    ? ti('portfolio.wealth.sinDatos')
                                                    : f.formatNumber(trade.estimated_days_to_trade, { maximumFractionDigits: 1 })}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                        {data.rebalance.totals ? (
                            <p className="mt-2 text-xs text-gray-400">
                                {ti('portfolio.wealth.cashAfter')}: {money(data.rebalance.totals.cash_after_base)}
                                {' · '}{ti('portfolio.wealth.turnover')}: {pct(data.rebalance.totals.turnover_pct)}
                                {' · '}{ti('portfolio.wealth.tax')}: {money(data.rebalance.totals.estimated_tax_base)}
                            </p>
                        ) : null}
                    </>
                )}
            </section>

            <section>
                <h3 className="mb-2 flex items-center gap-1 text-base font-semibold text-gray-100">{ti('portfolio.wealth.income')}<InfoTip label={ti('portfolio.wealth.income')}><p>{data.income_forecast.note}</p></InfoTip></h3>
                <div className="overflow-x-auto rounded-xl border border-gray-800">
                    <table className="w-full min-w-[560px] text-left text-sm">
                        <thead className="bg-gray-900/60 text-xs uppercase text-gray-500">
                            <tr>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.scenario')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.dividends')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.interest')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.total')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {Object.entries(data.income_forecast.scenarios).map(([key, scenario]) => (
                                <tr className="border-t border-gray-800 text-gray-300" key={key}>
                                    <td className="px-3 py-2">{SCENARIO_KEYS[key] ? ti(SCENARIO_KEYS[key] as never) : key}</td>
                                    <td className="px-3 py-2">{money(scenario.annual_dividends_base)}</td>
                                    <td className="px-3 py-2">{money(scenario.annual_interest_base)}</td>
                                    <td className="px-3 py-2 font-medium text-gray-100">{money(scenario.annual_total_base)}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                {data.income_forecast.cash_without_known_rate.length ? (
                    <p className="mt-2 text-xs text-gray-400">
                        {ti('portfolio.wealth.cashNoRate')}:{' '}
                        {data.income_forecast.cash_without_known_rate
                            .map((c) => `${sourceDisplay(c.source, ti)} ${money(c.balance_base)}`)
                            .join(', ')}
                    </p>
                ) : null}
            </section>

            <section>
                <h3 className="mb-2 flex items-center gap-1 text-base font-semibold text-gray-100">{ti('portfolio.wealth.decisions')}{data.decisions.note ? <InfoTip label={ti('portfolio.wealth.decisions')}><p>{data.decisions.note}</p></InfoTip> : null}</h3>
                {data.decisions.by_currency.map((bucket) => (
                    <p className="text-sm text-gray-300" key={bucket.currency ?? 'nd'}>
                        {bucket.beat_alternative}/{bucket.comparable} {ti('portfolio.wealth.beat')}
                        {' · '}{money(bucket.difference_vs_alternative, bucket.currency ?? base)}
                    </p>
                ))}
                <div className="mt-2 overflow-x-auto rounded-xl border border-gray-800">
                    <table className="w-full min-w-[640px] text-left text-sm">
                        <thead className="bg-gray-900/60 text-xs uppercase text-gray-500">
                            <tr>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.date')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.action')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.ticker')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.alternative')}</th>
                                <th scope="col" className="px-3 py-2">{ti('portfolio.wealth.difference')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.decisions.items.slice(0, 25).map((item) => (
                                <tr className="border-t border-gray-800 text-gray-300" key={item.transaction_id}>
                                    <td className="px-3 py-2">{f.formatDate(item.trade_date)}</td>
                                    <td className="px-3 py-2">{item.action === 'buy' ? ti('portfolio.wealth.buy') : ti('portfolio.wealth.sell')}</td>
                                    <td className="px-3 py-2 font-medium text-gray-100">{item.ticker ?? '—'}</td>
                                    <td className="px-3 py-2">
                                        {item.alternative === 'mantener_caja'
                                            ? ti('portfolio.wealth.altCash')
                                            : ti('portfolio.wealth.altNoSell')}
                                    </td>
                                    <td className="px-3 py-2">
                                        {item.status === 'SIN_DATOS'
                                            ? `${ti('portfolio.wealth.sinDatos')} (${item.reason ?? ''})`
                                            : money(item.difference_vs_alternative, item.currency ?? base)}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </section>

        </div>
    );
}
