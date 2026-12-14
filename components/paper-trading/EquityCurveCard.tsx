'use client';

/**
 * Curva de capital de la cuenta demo (tras `PAPER_EQUITY_CURVE_ENABLED`).
 * Una línea por divisa con actividad; el método —valoración al último
 * precio introducido por el usuario, sin cotizaciones de mercado— va tras
 * la (i), no como texto permanente sobre la gráfica.
 */

import { Info } from 'lucide-react';

import { Stat } from '@/components/ui/stat';
import { useFormat, useT } from '@/lib/i18n/client';
import type { EquityCurve, EquitySeries } from '@/lib/paper-trading/equity-curve';

const WIDTH = 640;
const HEIGHT = 160;
const PAD = 8;

function polyline(series: EquitySeries): string {
    const values = series.points.map((point) => point.equity);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    return values
        .map((value, index) => {
            const x = PAD + (index / Math.max(1, values.length - 1)) * (WIDTH - PAD * 2);
            const y = HEIGHT - PAD - ((value - min) / span) * (HEIGHT - PAD * 2);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(' ');
}

export function EquityCurveCard({ curve }: { curve: EquityCurve }) {
    const ti = useT();
    const f = useFormat();
    const visible = curve.series.filter((series) => series.points.length > 1);
    if (visible.length === 0) return null;
    return (
        <section
            aria-label={ti('paperTrading.equityCurve.title')}
            className="mt-6 rounded-xl border border-gray-800 bg-gray-900/40 p-4"
        >
            <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-gray-100">
                    {ti('paperTrading.equityCurve.title')}
                </h2>
                <details className="group relative">
                    <summary
                        aria-label={ti('paperTrading.equityCurve.methodLabel')}
                        className="flex size-8 cursor-pointer list-none items-center justify-center rounded-full text-gray-400 hover:text-gray-200 [&::-webkit-details-marker]:hidden"
                    >
                        <Info className="size-4" aria-hidden="true" />
                    </summary>
                    <p className="absolute left-0 z-10 mt-1 w-72 max-w-[80vw] rounded-lg border border-gray-700 bg-gray-900 p-3 text-sm text-gray-300 shadow-lg">
                        {ti('paperTrading.equityCurve.method')}
                    </p>
                </details>
            </div>
            {visible.map((series) => (
                <div key={series.currency} className="mt-4">
                    <svg
                        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
                        role="img"
                        aria-label={ti('paperTrading.equityCurve.chartLabel', { currency: series.currency })}
                        className="h-32 w-full"
                        preserveAspectRatio="none"
                    >
                        <polyline
                            points={polyline(series)}
                            fill="none"
                            strokeWidth="2"
                            className={series.endEquity >= series.startEquity ? 'stroke-teal-300' : 'stroke-red-300'}
                        />
                    </svg>
                    <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                        <Stat
                            size="sm"
                            label={ti('paperTrading.equityCurve.endEquity', { currency: series.currency })}
                            value={f.formatMoney(series.endEquity, series.currency)}
                        />
                        {series.changePct !== null ? (
                            <Stat
                                size="sm"
                                label={ti('paperTrading.equityCurve.change')}
                                value={f.formatPercent(series.changePct, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                tone={series.changePct > 0 ? 'good' : series.changePct < 0 ? 'bad' : 'default'}
                            />
                        ) : null}
                        <Stat
                            size="sm"
                            label={ti('paperTrading.equityCurve.maxDrawdown')}
                            value={f.formatPercent(series.maxDrawdownPct, { fromRatio: false, digits: 2 })}
                        />
                        <Stat
                            size="sm"
                            label={ti('paperTrading.equityCurve.operations')}
                            value={String(series.points.length - 1)}
                        />
                    </div>
                </div>
            ))}
            {curve.skipped > 0 ? (
                <p className="mt-3 text-sm text-gray-400">
                    {ti('paperTrading.equityCurve.skipped', { count: curve.skipped })}
                </p>
            ) : null}
        </section>
    );
}
