'use client';

import { useId, useState } from 'react';
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import { useT, useFormat } from '@/lib/i18n/client';
import { navYDomain } from '@/lib/portfolio/nav-domain';
import { useReducedMotion } from '@/hooks/useReducedMotion';

export type NavPoint = {
    date: string;
    value: number;
};

type Props = {
    data: NavPoint[];
    /** Divisa base de la cartera (la misma que el resumen). */
    currency?: string;
};

// La dirección del saldo no es la rentabilidad ni la ganancia desde la
// compra: una aportación o retirada también puede mover esta serie.
function visibleTrend(data: NavPoint[], ti: ReturnType<typeof useT>) {
    const first = data[0]?.value;
    const last = data.at(-1)?.value;
    if (data.length < 2 || first == null || last == null || !Number.isFinite(first) || !Number.isFinite(last)) {
        return null;
    }
    if (last > first) return { color: '#14b8a6', arrow: '↑', label: ti('portfolio.navChart.higher') };
    if (last < first) return { color: '#ef4444', arrow: '↓', label: ti('portfolio.navChart.lower') };
    return { color: '#a1a1aa', arrow: '→', label: ti('portfolio.navChart.unchanged') };
}

/** Gráfico de área del NAV (carga diferida: recharts no va al bundle inicial). */
export default function PortfolioNavChart({ data, currency = 'USD' }: Props) {
    const [showTable, setShowTable] = useState(false);
    const tableId = useId();
    const ti = useT();
    const reducedMotion = useReducedMotion();
    const f = useFormat();
    const trend = visibleTrend(data, ti);
    const color = trend?.color ?? '#a1a1aa';
    const values = data.map((point) => point.value);
    const minimum = Math.min(...values);
    const maximum = Math.max(...values);
    const money = (value: number) => f.formatMoney(value, currency);
    const summary = data.length
        ? ti('portfolio.navChart.summaryAria', {
            firstDate: data[0].date,
            firstValue: f.formatMoney(data[0].value, currency),
            lastDate: data[data.length - 1].date,
            lastValue: f.formatMoney(data[data.length - 1].value, currency),
            minValue: money(minimum),
            maxValue: money(maximum),
        })
        : undefined;
    return <div className="flex h-full w-full min-w-0 flex-col">
        <div className="flex shrink-0 items-center justify-between gap-2 text-sm">
            <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-gray-300">
                <span>{currency}</span>
                {trend && <span className="inline-flex items-center gap-1">
                    <span aria-hidden="true">{trend.arrow}</span>
                    <span>{trend.label}</span>
                </span>}
            </span>
            <button type="button" className="inline-flex min-h-11 items-center rounded-sm px-1 text-teal-300 underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-teal-300"
                aria-expanded={showTable} aria-controls={tableId} onClick={() => setShowTable((shown) => !shown)}>
                {ti(showTable ? 'portfolio.navChart.showChart' : 'portfolio.navChart.showTable')}
            </button>
        </div>
        {!showTable && <div className="min-h-0 w-full flex-1" role="img" aria-label={summary}>
        <ResponsiveContainer
            width="100%"
            height="100%"
            // Recharts 3.11 mide antes de pintar si hay ResizeObserver.
            // Adelantar un ancho móvil calibra mal el eje Y en escritorio:
            // el primer dígito queda fuera del SVG hasta cambiar el periodo.
            initialDimension={typeof ResizeObserver === 'undefined' ? { width: 320, height: 156 } : undefined}
        >
            {/* accessibilityLayer=false: Recharts 3 pinta el SVG focable con role=application; dentro del role=img con resumen seria un stop de Tab sin nombre. El dato va en la tabla sr-only de abajo. */}
            {/* Al ampliar el texto, el máximo puede sobresalir por arriba y
                los millares por la izquierda durante un cambio de rango. */}
            <AreaChart data={data} margin={{ top: 14, right: 5, left: 12, bottom: 5 }} accessibilityLayer={false}>
                <defs>
                    <linearGradient id="colorValue" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor={color} stopOpacity={0.3} />
                        <stop offset="95%" stopColor={color} stopOpacity={0} />
                    </linearGradient>
                </defs>
                <XAxis
                    dataKey="date"
                    axisLine={false}
                    tickLine={false}
                    // #a1a1aa = gray-500 de la paleta del repo (globals.css):
                    // 7,4:1 sobre el fondo real del grafico (#111111, medido en prod).
                    tick={{ fill: '#a1a1aa', fontSize: 11 }}
                    interval="preserveStartEnd"
                    minTickGap={28}
                    tickMargin={6}
                />
                <YAxis
                    domain={navYDomain(values)}
                    width="auto"
                    tick={{ fill: '#a1a1aa', fontSize: 11 }}
                    tickFormatter={money}
                    ticks={money(minimum) === money(maximum) ? [minimum] : [minimum, maximum]}
                    axisLine={false}
                    tickLine={false}
                    interval={0}
                />
                <Tooltip
                    contentStyle={{
                        backgroundColor: '#1f2937',
                        border: '1px solid #374151',
                        borderRadius: '8px',
                    }}
                    labelStyle={{ color: '#9ca3af' }}
                    formatter={(value) => [f.formatMoney(Number(value), currency), ti('portfolio.navChart.valueLabel')]}
                />
                <Area
                    type="monotone"
                    dataKey="value"
                    stroke={color}
                    strokeWidth={2}
                    fillOpacity={1}
                    fill="url(#colorValue)"
                    isAnimationActive={!reducedMotion}
                />
            </AreaChart>
        </ResponsiveContainer>
        </div>}
        {data.length ? (
            <div className={showTable ? 'min-h-0 flex-1 overflow-auto' : undefined}
                role={showTable ? 'region' : undefined} aria-label={showTable ? summary : undefined}
                tabIndex={showTable ? 0 : undefined}>
            <table id={tableId} className={showTable ? 'w-full text-left text-sm tabular-nums text-gray-200' : 'sr-only'}>
                <caption className="sr-only">{summary}</caption>
                <thead className="sticky top-0 bg-surface-1 text-gray-300">
                    <tr>
                        <th className="py-1" scope="col">{ti('common.labels.date')}</th>
                        <th className="py-1 text-right" scope="col">{ti('portfolio.navChart.valueLabel')}</th>
                    </tr>
                </thead>
                <tbody>
                    {data.map((point, index) => (
                        <tr key={`${point.date}-${index}`}>
                            <th className="py-1 font-normal" scope="row">{point.date}</th>
                            <td className="py-1 text-right">{money(point.value)}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
            </div>
        ) : null}
    </div>;
}
