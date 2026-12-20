'use client';

import Link from 'next/link';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import type { PortfolioHolding } from '@/lib/actions/portfolio.actions';
import { PieChart as PieChartIcon } from 'lucide-react';
import { useT, useFormat } from '@/lib/i18n/client';
import { useChartColors } from '@/lib/charts/chart-colors';
import { COLOR_KEYS } from './allocation-colors';
import { buildAllocationSlices, CASH_SLICE_SYMBOL, valuedOpenHoldings } from '@/lib/portfolio-allocation';
import { netRisk, weightOnNet } from '@/lib/portfolio/net-risk';
import { formatWipeoutShock } from '@/lib/portfolio/wipeout-display';

type Props = {
    holdings: PortfolioHolding[];
    /** Caja en divisa base con su signo real (negativa = margen). NO entra
     *  en el reparto: se muestra como línea aparte (decisión de producto, 11 oct). */
    cash?: number | null;
    /** Moneda base para el importe de la caja. */
    baseCurrency?: string;
    /** Patrimonio neto (bruto + caja − deuda) y valor bruto: con deuda de
     *  margen el peso entre posiciones esconde el apalancamiento, así que
     *  cada fila declara también su peso sobre el neto y la tarjeta los
     *  escenarios −20 %/−40 % sobre el neto (lib/portfolio/net-risk). */
    netValue?: number | null;
    valuationComplete?: boolean;
    equityValue?: number | null;
    /** Σ|posición| del motor: el bruto no se deriva del equity firmado. */
    grossExposureValue?: number | null;
    marginDebt?: number | null;
};

/**
 * Distribución compacta: barras horizontales con el peso legible junto a
 * cada símbolo (ASTS 58,6 %, BN 14,7 %…). Antes un donut de 250 px con
 * la leyenda debajo ocupaba media pantalla y dejaba huecos muertos en la
 * rejilla (captura 14-dic-2026). Los pesos reparten solo entre
 * posiciones con valor conocido sobre el bruto Σ|posición| (un corto
 * pesa en negativo y las magnitudes suman ~100 %); la caja va aparte.
 */
export default function PortfolioAllocation({ holdings, cash, baseCurrency, netValue, equityValue, grossExposureValue, marginDebt, valuationComplete = true }: Props) {
    const chartColors = useChartColors();
    const ti = useT();
    const f = useFormat();
    const hasCash = typeof cash === 'number' && cash !== 0;
    if (holdings.length === 0 && !hasCash) {
        return (
            <Card>
                <CardHeader className="pb-2">
                    <CardTitle className="text-gray-100 flex items-center gap-2">
                        <PieChartIcon className="h-5 w-5 text-teal-400" />
                        {ti('portfolio.allocation.emptyTitle')}
                    </CardTitle>
                </CardHeader>
                <CardContent>
                    <div className="text-center py-8">
                        <p className="text-gray-400">{ti('portfolio.allocation.emptyHint')}</p>
                    </div>
                </CardContent>
            </Card>
        );
    }

    // Solo posiciones CON valor conocido; una sin valor o en suspensión
    // queda fuera y se avisa en gris, nunca entra mudamente con 0 %.
    // El coste ausente (conciliación IBKR) NO excluye: el reparto pesa
    // valores de mercado, no costes.
    // Un corto (cantidad < 0) es posición abierta: entra en el reparto
    // con peso negativo, igual que entra en el neto y en el bruto.
    // Solo cantidad 0 (posición cerrada con fila rancia) queda fuera.
    const knownHoldings = valuedOpenHoldings(holdings);
    const missingCount = holdings.filter((holding) => holding.quantity !== 0).length - knownHoldings.length;
    const slices = buildAllocationSlices(knownHoldings);
    const topSlice = slices[0] ?? null;
    // Las barras se normalizan sobre lo conocido, no sobre toda la cartera.
    const fullNet = valuationComplete && missingCount === 0;
    const concentrationSlice = fullNet && topSlice && topSlice.symbol !== CASH_SLICE_SYMBOL
        && Math.abs(topSlice.percentage) >= 50 ? topSlice : null;
    // Riesgo sobre el neto: solo se pinta cuando hay deuda (sin deuda el
    // peso entre posiciones y el peso sobre el neto casi coinciden y la
    // segunda columna sería ruido) y el neto es positivo.
    const risk = fullNet ? netRisk({ equityValue, grossExposureValue, cash, marginDebt, totalValue: netValue }) : null;
    const showNetRisk = risk !== null && risk.leveraged && risk.grossExposurePctNet !== null;
    const topWeightNet = concentrationSlice ? weightOnNet(concentrationSlice.value, netValue) : null;

    const wipeout = risk?.wipeoutShockPct == null ? null : formatWipeoutShock(f, Math.abs(risk.wipeoutShockPct), 0);

    return (
        <div className="@container surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 mb-3">
                <span className="text-gray-400 text-sm font-medium">{ti('portfolio.allocation.title')}</span>
                <span className="text-sm text-gray-500">{ti(showNetRisk ? 'portfolio.allocation.weightsNoteNet' : 'portfolio.allocation.weightsNote')}</span>
            </div>

            {slices.length > 0 ? (
                <ul id="portfolio-allocation-legend" className="w-full space-y-1.5">
                    {slices.map((item, index) => (
                        <li key={item.symbol} className="flex min-w-0 flex-wrap items-center gap-x-3 @sm:flex-nowrap">
                            <Link prefetch={false}
                                href={`/research/${item.symbol}`}
                                className="inline-flex min-h-11 w-16 shrink-0 items-center text-sm font-medium text-gray-200 truncate hover:text-teal-300 transition-colors"
                            >
                                {item.symbol}
                            </Link>
                            <span className="h-2.5 min-w-0 flex-1 overflow-hidden rounded-full bg-gray-800" aria-hidden="true">
                                <span
                                    className="block h-full rounded-full"
                                    style={{
                                        width: `${Math.min(Math.abs(item.percentage), 100)}%`,
                                        backgroundColor: chartColors[COLOR_KEYS[index % COLOR_KEYS.length]],
                                    }}
                                />
                            </span>
                            <span className="min-w-14 shrink-0 whitespace-nowrap text-right text-sm text-gray-300 tabular-nums">
                                {f.formatPercent(item.percentage, { fromRatio: false, digits: 1 })}
                            </span>
                            {showNetRisk && weightOnNet(item.value, netValue) !== null ? (
                                <span
                                    className="min-w-20 shrink-0 basis-full whitespace-nowrap text-right text-sm font-semibold text-gray-200 tabular-nums @sm:basis-auto"
                                    data-testid={`allocation-net-weight-${item.symbol}`}
                                    title={ti('portfolio.allocation.netWeightTitle')}
                                >
                                    {f.formatPercent(weightOnNet(item.value, netValue), { fromRatio: true, digits: 1 })}
                                </span>
                            ) : null}
                        </li>
                    ))}
                </ul>
            ) : (
                <p className="py-4 text-center text-sm text-gray-500">{ti('portfolio.allocation.noValues')}</p>
            )}

            {concentrationSlice ? (
                <p className="mt-3 text-sm text-gray-400">
                    {showNetRisk && topWeightNet !== null
                        ? ti('portfolio.allocation.concentrationNet', {
                            symbol: concentrationSlice.symbol,
                            pct: f.formatPercent(Math.abs(concentrationSlice.percentage), { fromRatio: false, digits: 1 }),
                            netPct: f.formatPercent(Math.abs(topWeightNet), { fromRatio: true, digits: 1 }),
                        })
                        : ti('portfolio.allocation.concentration', { symbol: concentrationSlice.symbol, pct: f.formatPercent(Math.abs(concentrationSlice.percentage), { fromRatio: false, digits: 1 }) })}
                </p>
            ) : null}

            {!fullNet && (typeof marginDebt === 'number' ? marginDebt > 0 : typeof cash === 'number' && cash < 0) ? (
                <p className="mt-3 text-sm text-gray-400">{ti('portfolio.allocation.netRiskIncomplete')}</p>
            ) : null}

            {showNetRisk && risk ? (
                <div className="mt-3 space-y-1 border-t border-gray-800 pt-3 text-sm text-gray-400" data-testid="allocation-net-risk">
                    <p>
                        {ti('portfolio.allocation.netExposure', {
                            grossPct: f.formatPercent(risk.grossExposurePctNet, { fromRatio: true, digits: 0 }),
                            debt: f.formatMoney(risk.marginDebt, baseCurrency ?? 'EUR'),
                            debtPct: f.formatPercent(risk.debtPctNet, { fromRatio: true, digits: 0 }),
                        })}
                    </p>
                    <p>
                        {risk.scenarios.map((scenario) => ti('portfolio.allocation.netScenario', {
                            shock: f.formatPercent(Math.abs(scenario.shockPct), { fromRatio: true, digits: 0 }),
                            netChange: f.formatPercent(scenario.netChangePct, { fromRatio: true, digits: 1, signDisplay: 'always' }),
                            netAfter: f.formatMoney(scenario.netAfter, baseCurrency ?? 'EUR'),
                        })).join(' · ')}
                    </p>
                    {wipeout !== null ? (
                        <p>{wipeout.kind === 'interval'
                            ? ti('portfolio.allocation.netWipeoutBelowPrecision', { limit: wipeout.upper })
                            : ti('portfolio.allocation.netWipeout', { shock: wipeout.value })}</p>
                    ) : null}
                    {/* Un solo N/D honesto: sin requisito de mantenimiento ni
                        tipo del bróker no hay distancia a margin call, buffer
                        ni coste anual que calcular sin inventarlos. */}
                    <p className="text-gray-500">{ti('portfolio.allocation.marginUnknown')}</p>
                </div>
            ) : null}

            {missingCount > 0 && (
                <p className="mt-2 text-sm text-gray-500">
                    {ti('portfolio.allocation.incomplete', { count: `${missingCount} ${missingCount === 1 ? ti('portfolio.allocation.positionOne') : ti('portfolio.allocation.positionMany')}` })}
                </p>
            )}

            {typeof cash === 'number' && cash !== 0 && (
                <div className="mt-3 flex items-center justify-between border-t border-gray-800 pt-3 text-sm">
                    <span className="text-gray-400">{cash < 0 ? ti('portfolio.allocation.cashMargin') : ti('portfolio.allocation.cash')}</span>
                    <span className={`tabular-nums ${cash < 0 ? 'text-red-400' : 'text-gray-300'}`}>
                        {f.formatMoney(cash, baseCurrency ?? 'EUR')}
                    </span>
                </div>
            )}
        </div>
    );
}
