'use client';

import Link from 'next/link';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import type { PortfolioHolding } from '@/lib/actions/portfolio.actions';
import { PieChart as PieChartIcon } from 'lucide-react';
import { useT, useFormat } from '@/lib/i18n/client';
import { COLORS } from './allocation-colors';
import { buildAllocationSlices, CASH_SLICE_SYMBOL } from '@/lib/portfolio-allocation';

type Props = {
    holdings: PortfolioHolding[];
    /** Caja en divisa base con su signo real (negativa = margen). NO entra
     *  en el reparto: se muestra como línea aparte (decisión de producto, 11 oct). */
    cash?: number | null;
    /** Moneda base para el importe de la caja. */
    baseCurrency?: string;
};

/**
 * Distribución compacta: barras horizontales con el peso legible junto a
 * cada símbolo (ASTS 58,6 %, BN 14,7 %…). Antes un donut de 250 px con
 * la leyenda debajo ocupaba media pantalla y dejaba huecos muertos en la
 * rejilla (captura 14-dic-2026). Los pesos reparten solo entre
 * posiciones con valor conocido y suman ~100 %; la caja va aparte.
 */
export default function PortfolioAllocation({ holdings, cash, baseCurrency }: Props) {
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
    const knownHoldings = holdings.filter((holding) => !holding.valueMissing && !holding.valuationHold && (holding.quantity === undefined || holding.quantity > 0));
    const missingCount = holdings.filter((holding) => (holding.quantity === undefined || holding.quantity > 0)).length - knownHoldings.length;
    const slices = buildAllocationSlices(knownHoldings);
    const topSlice = slices[0] ?? null;
    const concentrationSlice = topSlice && topSlice.symbol !== CASH_SLICE_SYMBOL && topSlice.percentage >= 50 ? topSlice : null;

    return (
        <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 mb-3">
                <span className="text-gray-400 text-sm font-medium">{ti('portfolio.allocation.title')}</span>
                <span className="text-xs text-gray-500">{ti('portfolio.allocation.weightsNote')}</span>
            </div>

            {slices.length > 0 ? (
                <ul id="portfolio-allocation-legend" className="w-full space-y-1.5 md:pr-24">
                    {slices.map((item, index) => (
                        <li key={item.symbol} className="flex min-w-0 items-center gap-3">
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
                                        width: `${Math.min(Math.max(item.percentage, 0), 100)}%`,
                                        backgroundColor: COLORS[index % COLORS.length],
                                    }}
                                />
                            </span>
                            <span className="w-14 shrink-0 text-right text-sm text-gray-300 tabular-nums">
                                {f.formatPercent(item.percentage, { fromRatio: false, digits: 1 })}
                            </span>
                        </li>
                    ))}
                </ul>
            ) : (
                <p className="py-4 text-center text-sm text-gray-500">{ti('portfolio.allocation.noValues')}</p>
            )}

            {concentrationSlice ? (
                <p className="mt-3 text-sm text-gray-400">
                    {ti('portfolio.allocation.concentration', { symbol: concentrationSlice.symbol, pct: f.formatPercent(concentrationSlice.percentage, { fromRatio: false, digits: 1 }), tenths: Math.round(concentrationSlice.percentage / 10) })}
                </p>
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
