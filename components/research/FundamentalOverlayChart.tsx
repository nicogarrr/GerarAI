'use client';

/**
 * Overlay fundamental con índices de precio, ventas, FCF y margen, y exportación a PNG.
 * El Terminal ya trae las series. El precio conserva el último cierre observado
 * por año natural anterior, no un cierre fiscal inferido.
 */
import { useEffect, useMemo, useRef, useState } from 'react';

import { useChartColors } from '@/lib/charts/chart-colors';
import { Download } from 'lucide-react';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';
import { MAX_CHART_RANGE } from '@/lib/market/chart-ranges';
import { downloadBlob } from '@/lib/download-blob';
import { useFormat, useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import { metricLabel } from '@/lib/research/metric-labels';
import {
    buildFundamentalOverlay, priorCalendarYearPrices,
    type OverlayMetricInput, type OverlaySeries, type OverlaySeriesId,
} from '@/lib/research/fundamental-overlay';

// Los roles se resuelven en chart-colors (UI-14 fase 3): el PNG exportado
// lleva el MISMO valor resuelto (tambien en forced-colors).

const W = 720;
const H = 260;
const PAD = { top: 12, right: 12, bottom: 24, left: 44 };

export default function FundamentalOverlayChart({ ticker, metrics, locale }: {
    ticker?: string;
    metrics: ReadonlyArray<OverlayMetricInput>;
    locale: Locale;
}) {
    const t = useT();
    const { formatMarketDate } = useFormat();
    const chartColors = useChartColors();
    const COLORS: Record<OverlaySeriesId, string> = { price: chartColors.fundPrice, revenue: chartColors.fundRevenue, fcf: chartColors.fundFcf, margin: chartColors.fundMargin };
    // Trazo por serie, no solo tinta: en forced-colors las cuatro tintas se
    // reducen a un ciclo de CanvasText/GrayText y Precio/Margen quedaban
    // identicos en pantalla y en la descarga PNG.
    const DASH: Record<OverlaySeriesId, string | undefined> = { price: undefined, revenue: '8 4', fcf: '2 4', margin: '10 4 2 4' };
    const dashFor = (id: OverlaySeriesId): number[] => (DASH[id] ? DASH[id]!.split(' ').map(Number) : []);
    const [observations, setObservations] = useState<{ ticker: string; closes: ReturnType<typeof priorCalendarYearPrices> } | null>(null);
    const [hidden, setHidden] = useState<ReadonlySet<OverlaySeriesId>>(() => new Set());
    const svgRef = useRef<SVGSVGElement>(null);

    useEffect(() => {
        if (!ticker) return;
        let cancelled = false;
        getCompanyChartHistory(ticker, MAX_CHART_RANGE)
            .then((data) => { if (!cancelled) setObservations({ ticker, closes: priorCalendarYearPrices(data.bars) }); })
            .catch(() => undefined);
        return () => { cancelled = true; };
    }, [ticker]);

    const current = observations?.ticker === ticker ? observations : null;
    const series = useMemo(() => buildFundamentalOverlay(metrics, current?.closes ?? []), [metrics, current]);
    const lastPriceDate = series.find((row) => row.id === 'price')?.points.at(-1)?.observedDate;
    const visible = series.filter((row) => !hidden.has(row.id));

    const labelFor = (row: OverlaySeries): string => {
        if (row.id === 'price') return t('research.terminalSection.overlay.price');
        if (row.id === 'revenue') return t('research.terminalSection.overlay.revenue');
        if (row.id === 'fcf') return t('research.terminalSection.overlay.fcf');
        return metricLabel(row.metric, locale);
    };
    const growthFor = (row: OverlaySeries): string | null => {
        const pct = (value: number) => `${value >= 0 ? '+' : ''}${value.toLocaleString(locale === 'en' ? 'en-US' : 'es-ES', { maximumFractionDigits: 1 })}`;
        if (row.cagr !== null) return t('research.terminalSection.overlay.cagr', { pct: pct(row.cagr), from: String(row.firstYear), to: String(row.lastYear) });
        if (row.ppChange !== null) return t('research.terminalSection.overlay.ppChange', { pp: pct(row.ppChange), from: String(row.firstYear), to: String(row.lastYear) });
        return null;
    };

    if (series.length === 0) return null;

    const years = visible.flatMap((row) => row.points.map((p) => p.year));
    const values = visible.flatMap((row) => row.points.map((p) => p.indexed));
    const minYear = Math.min(...years, ...series.map((row) => row.firstYear));
    const maxYear = Math.max(...years, ...series.map((row) => row.lastYear));
    const rawMin = Math.min(0, ...values);
    const rawMax = Math.max(100, ...values);
    const span = rawMax - rawMin || 1;
    const minValue = rawMin - span * 0.05;
    const maxValue = rawMax + span * 0.05;
    const x = (year: number) => PAD.left + ((year - minYear) / Math.max(1, maxYear - minYear)) * (W - PAD.left - PAD.right);
    const y = (value: number) => PAD.top + (1 - (value - minValue) / (maxValue - minValue)) * (H - PAD.top - PAD.bottom);

    const exportPng = () => {
        const canvas = document.createElement('canvas');
        canvas.width = 1440;
        canvas.height = 810;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        ctx.fillStyle = chartColors.exportBg;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = chartColors.fundPrice;
        ctx.font = '600 34px system-ui, sans-serif';
        ctx.fillText(`${ticker ?? ''} · ${t('research.terminalSection.overlay.title')}`, 48, 64);
        ctx.font = '24px system-ui, sans-serif';
        ctx.fillStyle = chartColors.axis;
        ctx.fillText(t('research.terminalSection.overlay.baseNote'), 48, 102);
        const exportPriceDate = visible.some((row) => row.id === 'price') ? lastPriceDate : undefined;
        if (exportPriceDate) {
            ctx.fillText(t('research.terminalSection.overlay.priceNote'), 48, 132);
            ctx.fillText(t('research.terminalSection.overlay.priceLatest', { date: formatMarketDate(exportPriceDate) }), 48, 162);
        }
        const reasonY = exportPriceDate ? 192 : 132;
        ctx.fillText(t('research.terminalSection.overlay.peUnavailable'), 48, reasonY, canvas.width - 96);
        const plot = { left: 90, right: 1392, top: reasonY + 30, bottom: 645 };
        const px = (year: number) => plot.left + ((year - minYear) / Math.max(1, maxYear - minYear)) * (plot.right - plot.left);
        const py = (value: number) => plot.top + (1 - (value - minValue) / (maxValue - minValue)) * (plot.bottom - plot.top);
        ctx.strokeStyle = chartColors.grid;
        ctx.lineWidth = 1;
        ctx.fillStyle = chartColors.axis;
        ctx.textAlign = 'left';
        ctx.fillText(String(minYear), px(minYear), plot.bottom + 28);
        ctx.textAlign = 'right';
        ctx.fillText(String(maxYear), px(maxYear), plot.bottom + 28);
        ctx.textAlign = 'left';
        ctx.beginPath();
        ctx.moveTo(plot.left, py(100));
        ctx.lineTo(plot.right, py(100));
        ctx.stroke();
        for (const row of visible) {
            ctx.strokeStyle = COLORS[row.id];
            ctx.lineWidth = 3;
            ctx.setLineDash(dashFor(row.id));
            ctx.beginPath();
            row.points.forEach((point, index) => {
                if (index === 0) ctx.moveTo(px(point.year), py(point.indexed));
                else ctx.lineTo(px(point.year), py(point.indexed));
            });
            ctx.stroke();
        }
        ctx.setLineDash([]);
        ctx.font = '26px system-ui, sans-serif';
        visible.forEach((row, index) => {
            const growth = growthFor(row);
            // Leyenda en dos columnas para que no se salga del lienzo. La
            // muestra es un trazo con el mismo dash que la serie, no solo un
            // punto de color (forced-colors iguala las tintas).
            const lx = 48 + (index % 2) * 680;
            const ly = 728 + Math.floor(index / 2) * 36;
            ctx.strokeStyle = COLORS[row.id];
            ctx.lineWidth = 3;
            ctx.setLineDash(dashFor(row.id));
            ctx.beginPath();
            ctx.moveTo(lx, ly - 8);
            ctx.lineTo(lx + 40, ly - 8);
            ctx.stroke();
            ctx.setLineDash([]);
            ctx.fillStyle = COLORS[row.id];
            ctx.fillText(`${labelFor(row)}${growth ? ` · ${growth}` : ''}`, lx + 52, ly);
        });
        canvas.toBlob((blob) => {
            if (blob) downloadBlob(`${(ticker ?? 'empresa').toLowerCase()}-fundamentales.png`, blob);
        }, 'image/png');
    };

    return (
        <section className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5" data-testid="fundamental-overlay" aria-label={t('research.terminalSection.overlay.title')}>
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold text-gray-100">{t('research.terminalSection.overlay.title')}</h3>
                <button type="button" onClick={exportPng} className="inline-flex min-h-11 items-center gap-2 rounded-md border border-gray-800 px-3 text-sm text-gray-300 hover:text-teal-200">
                    <Download aria-hidden="true" className="h-4 w-4" />
                    {t('research.terminalSection.overlay.exportPng')}
                </button>
            </div>
            <div className="mb-3 space-y-1 text-xs text-gray-400">
                <p>{t('research.terminalSection.overlay.baseNote')}</p>
                {lastPriceDate ? <p>{t('research.terminalSection.overlay.priceNote')}{' '}
                    {t('research.terminalSection.overlay.priceLatest', { date: formatMarketDate(lastPriceDate) })}</p> : null}
                <p>{t('research.terminalSection.overlay.peUnavailable')}</p>
            </div>
            <div className="mb-3 flex flex-wrap gap-2">
                {series.map((row) => {
                    const growth = growthFor(row);
                    const off = hidden.has(row.id);
                    return (
                        <button
                            key={row.id}
                            type="button"
                            aria-pressed={!off}
                            onClick={() => setHidden((prev) => {
                                const next = new Set(prev);
                                if (next.has(row.id)) next.delete(row.id); else next.add(row.id);
                                return next;
                            })}
                            className={`inline-flex min-h-11 items-center gap-2 rounded-md border px-3 text-sm ${off ? 'border-gray-800 text-gray-500 line-through' : 'border-gray-700 text-gray-200'}`}
                        >
                            <svg aria-hidden="true" width="18" height="4" className="shrink-0"><line x1="0" y1="2" x2="18" y2="2" stroke={COLORS[row.id]} strokeWidth="2.5" strokeDasharray={DASH[row.id]} /></svg>
                            {labelFor(row)}{growth ? <span className="text-gray-400">· {growth}</span> : null}
                        </button>
                    );
                })}
            </div>
            <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={t('research.terminalSection.overlay.chartAria', { ticker: ticker ?? '' })}>
                <line x1={PAD.left} x2={W - PAD.right} y1={y(100)} y2={y(100)} stroke={chartColors.grid} strokeDasharray="4 4" />
                <text x={4} y={y(100) + 4} fill={chartColors.axis} fontSize="16">100</text>
                <text x={PAD.left} y={H - 6} fill={chartColors.axis} fontSize="16">{minYear}</text>
                <text x={W - PAD.right} y={H - 6} fill={chartColors.axis} fontSize="16" textAnchor="end">{maxYear}</text>
                {visible.map((row) => (
                    <polyline
                        key={row.id}
                        fill="none"
                        stroke={COLORS[row.id]}
                        strokeWidth="2"
                        strokeDasharray={DASH[row.id]}
                        points={row.points.map((point) => `${x(point.year)},${y(point.indexed)}`).join(' ')}
                    />
                ))}
                {visible.map((row) => row.points.map((point) => (
                    <circle key={`${row.id}-${point.year}`} cx={x(point.year)} cy={y(point.indexed)} r="2.5" fill={COLORS[row.id]}>
                        <title>{`${labelFor(row)} ${point.observedDate ? formatMarketDate(point.observedDate) : point.year}: ${point.indexed.toFixed(0)}`}</title>
                    </circle>
                )))}
            </svg>
        </section>
    );
}
