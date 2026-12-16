import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import FundamentalOverlayChart from '@/components/research/FundamentalOverlayChart';
import type { CompanyChartHistory } from '@/lib/actions/company-chart.actions';
import { formatMarketDate } from '@/lib/format';
import { LocaleProvider } from '@/lib/i18n/client';
import type { OverlayMetricInput } from '@/lib/research/fundamental-overlay';

const read = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: read }));

const history: CompanyChartHistory = {
    bars: [
        { date: '2024-12-31', close: 100, volume: null },
        { date: '2025-10-30', close: 120, volume: null },
        { date: '2026-07-10', close: 160, volume: null },
    ],
    currency: 'USD', source: 'Local fixture', resolution: 'D',
};
const revenue: OverlayMetricInput = {
    metric: 'revenue',
    series: [2024, 2025].map((year, index) => ({ period: `${year}-06-30:FY`, value: 100 + index * 10, unit: 'USD', status: 'reported', segment: null })),
};
const eps: OverlayMetricInput = {
    metric: 'eps_diluted',
    series: [2024, 2025].map((year, index) => ({ period: `${year}-06-30:FY`, value: 2 + index, unit: 'USD/share', status: 'reported', segment: null })),
};
const fcf: OverlayMetricInput = {
    metric: 'free_cash_flow',
    series: [2024, 2025].map((year, index) => ({ period: `${year}-06-30:FY`, value: 40 + index * 10, unit: 'USD', status: 'reported', segment: null })),
};
const margin: OverlayMetricInput = {
    metric: 'operating_margin',
    series: [2024, 2025].map((year, index) => ({ period: `${year}-06-30:FY`, value: 20 + index, unit: '%', status: 'reported', segment: null })),
};

beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-07-11T12:00:00Z'));
    read.mockReset().mockResolvedValue(history);
});
afterEach(() => vi.useRealTimers());

describe('fiscal close provenance for the chart', () => {
    it('shows why P/E is unavailable and dates the observed annual close without including the current year', async () => {
        render(<FundamentalOverlayChart ticker="SYNTH" metrics={[revenue, eps]} locale="es" />);
        const region = within(screen.getByRole('region', { name: 'Precio frente a fundamentales' }));
        await region.findByRole('button', { name: /^Precio/ });
        expect(region.getByRole('button', { name: /^Ventas/ })).toBeInTheDocument();
        expect(region.getByText(/^Precio: último cierre disponible de cada año natural anterior/)).toHaveTextContent(`Última fecha observada: ${formatMarketDate('2025-10-30')}.`);
        expect(region.getByText(/PER de ejercicio no disponible/)).toBeInTheDocument();
        expect(region.queryByRole('button', { name: /PER/ })).not.toBeInTheDocument();
        const chart = region.getByRole('img');
        const points = Array.from(chart.querySelectorAll('title'), (title) => title.textContent);
        expect(points).toContain(`Precio ${formatMarketDate('2025-10-30')}: 120`);
        expect(points).not.toContain(`Precio ${formatMarketDate('2026-07-10')}: 160`);
        expect(chart).not.toHaveTextContent('2026');
    });

    it('includes the reason P/E is unavailable in the exported PNG, after price provenance and above the plot', async () => {
        render(<FundamentalOverlayChart ticker="SYNTH" metrics={[revenue, eps, fcf, margin]} locale="es" />);
        await screen.findByRole('button', { name: /^Precio/ });
        const fillText = vi.fn<(text: string, x: number, y: number, maxWidth?: number) => void>();
        const moveTo = vi.fn<(x: number, y: number) => void>();
        const setLineDash = vi.fn<(segments: number[]) => void>();
        const canvas = { fillText, moveTo, fillRect: vi.fn(), beginPath: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), setLineDash };
        const contextSpy = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(canvas as unknown as CanvasRenderingContext2D);
        const blobSpy = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(() => {});
        try {
            fireEvent.click(screen.getByRole('button', { name: 'Exportar PNG' }));
            const reason = fillText.mock.calls.find(([text]) => text.includes('PER de ejercicio no disponible'));
            const date = fillText.mock.calls.find(([text]) => text.startsWith('Última fecha observada:'));
            expect(reason?.[0]).toBe(screen.getByText(/PER de ejercicio no disponible/).textContent);
            expect(date?.[2]).toBeLessThan(reason?.[2] ?? 0);
            expect(reason?.[2]).toBeLessThan(Math.min(...moveTo.mock.calls.map(([, y]) => y)));
            expect(reason?.[3]).toBe(1344);
            // Cada serie exporta con su trazo (no solo tinta, por forced-colors)
            // y el dash se reinicia a sólido tras cada muestra de la leyenda.
            const dashes = setLineDash.mock.calls.map(([segments]) => segments);
            expect(dashes).toContainEqual([]);
            expect(dashes).toContainEqual([8, 4]);
            expect(dashes).toContainEqual([2, 4]);
            expect(dashes).toContainEqual([10, 4, 2, 4]);
            expect(dashes.at(-1)).toEqual([]);
            // La descarga se produce (toBlob recibe el callback de downloadBlob).
            expect(blobSpy).toHaveBeenCalled();
        } finally {
            contextSpy.mockRestore();
            blobSpy.mockRestore();
        }
    });

    it('preserves a single observed price series and describes the missing P/E in English', async () => {
        render(<LocaleProvider locale="en"><FundamentalOverlayChart ticker="SYNTH" metrics={[eps]} locale="en" /></LocaleProvider>);
        const region = within(await screen.findByRole('region', { name: 'Price vs fundamentals' }));
        expect(region.getByRole('button', { name: /^Price/ })).toBeInTheDocument();
        expect(region.getByText(/Fiscal-year P\/E is unavailable/)).toBeInTheDocument();
        expect(region.queryByRole('button', { name: /P\/E/ })).not.toBeInTheDocument();
    });
});
