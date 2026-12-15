import { render, screen, within } from '@testing-library/react';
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

    it('preserves a single observed price series and describes the missing P/E in English', async () => {
        render(<LocaleProvider locale="en"><FundamentalOverlayChart ticker="SYNTH" metrics={[eps]} locale="en" /></LocaleProvider>);
        const region = within(await screen.findByRole('region', { name: 'Price vs fundamentals' }));
        expect(region.getByRole('button', { name: /^Price/ })).toBeInTheDocument();
        expect(region.getByText(/Fiscal-year P\/E is unavailable/)).toBeInTheDocument();
        expect(region.queryByRole('button', { name: /P\/E/ })).not.toBeInTheDocument();
    });
});
