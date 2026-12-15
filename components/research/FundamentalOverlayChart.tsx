'use client';

/**
 * Overlay fundamental: precio, ventas, FCF, margen y múltiplo (PER
 * derivado) rebasados a 100 en el primer ejercicio, con CAGR por
 * serie y exportación a PNG. Los fundamentales llegan ya cargados del
 * Terminal; el precio se pide a la acción de gráfico existente y se
 * reduce a cierres de fin de año. Sin al menos dos series con dos
 * ejercicios no se pinta nada (nada de gráfico vacío).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Download } from 'lucide-react';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';
import { downloadBlob } from '@/lib/download-blob';
import { useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import { metricLabel } from '@/lib/research/metric-labels';
import {
    buildFundamentalOverlay, yearEndCloses,
    type OverlayMetricInput, type OverlaySeries, type OverlaySeriesId,
} from '@/lib/research/fundamental-overlay';

const COLORS: Record<OverlaySeriesId, string> = {
    price: '#e5e7eb', revenue: '#2dd4bf', fcf: '#38bdf8', margin: '#fbbf24', multiple: '#f472b6',
};

const W = 720;
const H = 260;
const PAD = { top: 12, right: 12, bottom: 24, left: 44 };

export default function FundamentalOverlayChart({ ticker, metrics, locale }: {
    ticker?: string;
    metrics: ReadonlyArray<OverlayMetricInput>;
    locale: Locale;
}) {
    const t = useT();
    const [closes, setCloses] = useState<Array<{ year: number; value: number }>>([]);
    const [hidden, setHidden] = useState<ReadonlySet<OverlaySeriesId>>(() => new Set());
    const svgRef = useRef<SVGSVGElement>(null);

    useEffect(() => {
        if (!ticker) return;
        let cancelled = false;
        getCompanyChartHistory(ticker, 'Máx')
            .then((data) => { if (!cancelled) setCloses(yearEndCloses(data.bars)); })
            .catch(() => undefined);
        return () => { cancelled = true; };
    }, [ticker]);

    const series = useMemo(() => buildFundamentalOverlay(metrics, closes), [metrics, closes]);
    const visible = series.filter((row) => !hidden.has(row.id));

    const labelFor = (row: OverlaySeries): string => {
        if (row.id === 'price') return t('research.terminalSection.overlay.price');
        if (row.id === 'revenue') return t('research.terminalSection.overlay.revenue');
        if (row.id === 'fcf') return t('research.terminalSection.overlay.fcf');
        if (row.id === 'multiple') return t('research.terminalSection.overlay.multiple');
        return metricLabel(row.metric, locale);
    };
    const growthFor = (row: OverlaySeries): string | null => {
        const pct = (value: number) => `${value >= 0 ? '+' : ''}${value.toLocaleString(locale === 'en' ? 'en-US' : 'es-ES', { maximumFractionDigits: 1 })}`;
        if (row.cagr !== null) return t('research.terminalSection.overlay.cagr', { pct: pct(row.cagr), from: String(row.firstYear), to: String(row.lastYear) });
        if (row.ppChange !== null) return t('research.terminalSection.overlay.ppChange', { pp: pct(row.ppChange), from: String(row.firstYear), to: String(row.lastYear) });
        return null;
    };

    if (series.length < 2) return null;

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
        ctx.fillStyle = '#0b0f14';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#e5e7eb';
        ctx.font = '600 34px system-ui, sans-serif';
        ctx.fillText(`${ticker ?? ''} · ${t('research.terminalSection.overlay.title')}`, 48, 64);
        ctx.font = '24px system-ui, sans-serif';
        ctx.fillStyle = '#9ca3af';
        ctx.fillText(t('research.terminalSection.overlay.baseNote'), 48, 102);
        const plot = { left: 90, right: 1392, top: 150, bottom: 660 };
        const px = (year: number) => plot.left + ((year - minYear) / Math.max(1, maxYear - minYear)) * (plot.right - plot.left);
        const py = (value: number) => plot.top + (1 - (value - minValue) / (maxValue - minValue)) * (plot.bottom - plot.top);
        ctx.strokeStyle = '#374151';
        ctx.lineWidth = 1;
        for (const tick of [minYear, maxYear]) {
            ctx.fillStyle = '#9ca3af';
            ctx.fillText(String(tick), px(tick) - 24, plot.bottom + 36);
        }
        ctx.beginPath();
        ctx.moveTo(plot.left, py(100));
        ctx.lineTo(plot.right, py(100));
        ctx.stroke();
        for (const row of visible) {
            ctx.strokeStyle = COLORS[row.id];
            ctx.lineWidth = 3;
            ctx.beginPath();
            row.points.forEach((point, index) => {
                if (index === 0) ctx.moveTo(px(point.year), py(point.indexed));
                else ctx.lineTo(px(point.year), py(point.indexed));
            });
            ctx.stroke();
        }
        ctx.font = '26px system-ui, sans-serif';
        visible.forEach((row, index) => {
            ctx.fillStyle = COLORS[row.id];
            const growth = growthFor(row);
            // Leyenda en dos columnas para que no se salga del lienzo.
            ctx.fillText(`${labelFor(row)}${growth ? ` · ${growth}` : ''}`, 48 + (index % 2) * 680, 715 + Math.floor(index / 2) * 36);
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
            <p className="mb-3 text-xs text-gray-500">{t('research.terminalSection.overlay.baseNote')}</p>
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
                            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: COLORS[row.id] }} />
                            {labelFor(row)}{growth ? <span className="text-gray-400">· {growth}</span> : null}
                        </button>
                    );
                })}
            </div>
            <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={t('research.terminalSection.overlay.chartAria', { ticker: ticker ?? '' })}>
                <line x1={PAD.left} x2={W - PAD.right} y1={y(100)} y2={y(100)} stroke="#374151" strokeDasharray="4 4" />
                <text x={4} y={y(100) + 4} fill="#9ca3af" fontSize="11">100</text>
                <text x={PAD.left} y={H - 6} fill="#9ca3af" fontSize="11">{minYear}</text>
                <text x={W - PAD.right - 28} y={H - 6} fill="#9ca3af" fontSize="11">{maxYear}</text>
                {visible.map((row) => (
                    <polyline
                        key={row.id}
                        fill="none"
                        stroke={COLORS[row.id]}
                        strokeWidth="2"
                        points={row.points.map((point) => `${x(point.year)},${y(point.indexed)}`).join(' ')}
                    />
                ))}
                {visible.map((row) => row.points.map((point) => (
                    <circle key={`${row.id}-${point.year}`} cx={x(point.year)} cy={y(point.indexed)} r="2.5" fill={COLORS[row.id]}>
                        <title>{`${labelFor(row)} ${point.year}: ${point.indexed.toFixed(0)}`}</title>
                    </circle>
                )))}
            </svg>
        </section>
    );
}
