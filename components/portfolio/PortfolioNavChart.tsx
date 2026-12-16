'use client';

import { useId, useState } from 'react';
import { Area, AreaChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import { useT, useFormat } from '@/lib/i18n/client';
import { useChartColors } from '@/lib/charts/chart-colors';
import { navYDomain } from '@/lib/portfolio/nav-domain';
import { useReducedMotion } from '@/hooks/useReducedMotion';

export type NavPoint = {
    date: string;
    /** null = corte por hueco sin fotos: la línea no puentea ese tramo. */
    value: number | null;
    /** Instante (ms UTC) del día de calendario; si falta se deriva de date. */
    ts?: number;
};

type Props = {
    data: NavPoint[];
    /** Divisa base de la cartera (la misma que el resumen). */
    currency?: string;
};

// La dirección del saldo no es la rentabilidad ni la ganancia desde la
// compra: una aportación o retirada también puede mover esta serie.
function visibleTrend(data: NavPoint[], ti: ReturnType<typeof useT>) {
    const real = data.filter((point) => point.value != null);
    const first = real[0]?.value;
    const last = real.at(-1)?.value;
    if (real.length < 2 || first == null || last == null || !Number.isFinite(first) || !Number.isFinite(last)) {
        return null;
    }
    if (last > first) return { tone: 'up' as const, arrow: '↑', label: ti('portfolio.navChart.higher') };
    if (last < first) return { tone: 'down' as const, arrow: '↓', label: ti('portfolio.navChart.lower') };
    return { tone: 'flat' as const, arrow: '→', label: ti('portfolio.navChart.unchanged') };
}

/** Gráfico de área del NAV (carga diferida: recharts no va al bundle inicial). */
export default function PortfolioNavChart({ data, currency = 'USD' }: Props) {
    const [showTable, setShowTable] = useState(false);
    const tableId = useId();
    const ti = useT();
    const reducedMotion = useReducedMotion();
    const f = useFormat();
    const trend = visibleTrend(data, ti);
    const chartColors = useChartColors();
    const color = trend
        ? { up: chartColors.balanceUp, down: chartColors.balanceDown, flat: chartColors.balanceFlat }[trend.tone]
        : chartColors.balanceFlat;
    const real = data.filter((point): point is NavPoint & { value: number } => point.value != null && Number.isFinite(point.value));
    const values = real.map((point) => point.value);
    const minimum = values.length ? Math.min(...values) : 0;
    const maximum = values.length ? Math.max(...values) : 0;
    // Eje temporal numérico: con eje categórico 02/12→15/12 ocupaba lo mismo
    // que un día y el hueco sin fotos se leía como continuidad diaria.
    const chartData = data.map((point) => ({
        ...point,
        ts: point.ts ?? Date.parse(`${point.date}T00:00:00Z`),
    }));
    // Tramos sin fotos (punto null entre dos reales): se sombrean para que
    // el hueco se lea como «sin datos», no como una caída a cero ni como
    // espacio vacío del gráfico. La explicación va bajo el gráfico.
    const gapSegments: { x1: number; x2: number }[] = [];
    for (let i = 0; i < chartData.length; i += 1) {
        if (chartData[i].value != null) continue;
        const prev = [...chartData.slice(0, i)].reverse().find((point) => point.value != null);
        const next = chartData.slice(i + 1).find((point) => point.value != null);
        if (prev && next && !gapSegments.some((segment) => segment.x1 === prev.ts && segment.x2 === next.ts)) {
            gapSegments.push({ x1: prev.ts, x2: next.ts });
        }
    }
    const spansYears = real.length > 0 &&
        new Date(chartData.find((point) => point.value != null)?.ts ?? 0).getUTCFullYear() !==
        new Date(chartData.findLast((point) => point.value != null)?.ts ?? 0).getUTCFullYear();
    const tickDate = (ts: number) => f.formatMarketDate(
        new Date(ts).toISOString().slice(0, 10),
        { day: '2-digit', month: 'short', year: spansYears ? 'numeric' : undefined },
    );
    const money = (value: number) => f.formatMoney(value, currency);
    const summary = real.length
        ? ti('portfolio.navChart.summaryAria', {
            firstDate: f.formatMarketDate(real[0].date),
            firstValue: f.formatMoney(real[0].value, currency),
            lastDate: f.formatMarketDate(real[real.length - 1].date),
            lastValue: f.formatMoney(real[real.length - 1].value, currency),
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
            <AreaChart data={chartData} margin={{ top: 14, right: 5, left: 12, bottom: 5 }} accessibilityLayer={false}>
                <defs>
                    <linearGradient id="colorValue" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor={color} stopOpacity={0.3} />
                        <stop offset="95%" stopColor={color} stopOpacity={0} />
                    </linearGradient>
                </defs>
                <XAxis
                    dataKey="ts"
                    type="number"
                    scale="time"
                    domain={['dataMin', 'dataMax']}
                    tickFormatter={tickDate}
                    axisLine={false}
                    tickLine={false}
                    // chart-axis = gray-500 (globals.css): 7,4:1 sobre el
                    // fondo real del grafico (#111111, medido en prod) y
                    // sube con prefers-contrast / data-contrast="more".
                    tick={{ fill: chartColors.axis, fontSize: 11 }}
                    interval="preserveStartEnd"
                    minTickGap={28}
                    tickMargin={6}
                />
                <YAxis
                    domain={navYDomain(values)}
                    width="auto"
                    tick={{ fill: chartColors.axis, fontSize: 11 }}
                    tickFormatter={money}
                    ticks={money(minimum) === money(maximum) ? [minimum] : [minimum, maximum]}
                    axisLine={false}
                    tickLine={false}
                    interval={0}
                />
                <Tooltip
                    contentStyle={{
                        backgroundColor: chartColors.tooltipBg,
                        border: `1px solid ${chartColors.grid}`,
                        borderRadius: '8px',
                    }}
                    labelStyle={{ color: chartColors.axis }}
                    labelFormatter={(ts) => tickDate(Number(ts))}
                    formatter={(value) => [f.formatMoney(Number(value), currency), ti('portfolio.navChart.valueLabel')]}
                />
                {gapSegments.map((segment) => (
                    <ReferenceArea key={`${segment.x1}-${segment.x2}`} x1={segment.x1} x2={segment.x2} fill={chartColors.gap} fillOpacity={0.12} strokeOpacity={0} ifOverflow="hidden" />
                ))}
                <Area
                    type="monotone"
                    dataKey="value"
                    stroke={color}
                    strokeWidth={2}
                    fillOpacity={1}
                    fill="url(#colorValue)"
                    connectNulls={false}
                    // Un punto aislado tras un hueco (la valoración actual)
                    // no dibuja tramo: sin punto sería invisible.
                    dot={(props: { cx?: number; cy?: number; index?: number }) => {
                        const index = props.index ?? -1;
                        const isolated = chartData[index]?.value != null &&
                            (chartData[index - 1]?.value == null || chartData[index + 1]?.value == null);
                        return isolated && props.cx != null && props.cy != null
                            ? <circle key={index} cx={props.cx} cy={props.cy} r={3.5} fill={color} stroke={chartColors.pointOutline} strokeWidth={1.5} />
                            : <g key={index} />;
                    }}
                    isAnimationActive={!reducedMotion}
                />
            </AreaChart>
        </ResponsiveContainer>
        </div>}
        {real.length ? (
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
                    {real.map((point, index) => (
                        <tr key={`${point.date}-${index}`}>
                            <th className="py-1 font-normal" scope="row">{f.formatMarketDate(point.date)}</th>
                            <td className="py-1 text-right">{money(point.value)}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
            </div>
        ) : null}
    </div>;
}
