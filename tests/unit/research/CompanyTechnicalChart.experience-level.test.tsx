import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
vi.mock('@/lib/research/chart-events-fetch', () => ({ fetchChartEvents: vi.fn(() => new Promise(() => undefined)) }));
vi.mock('lightweight-charts', () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } }));

const history = Array.from({ length: 60 }, (_, i) => ({
    date: new Date(Date.UTC(2025, 10, 1 + i + (i >= 30 ? 10 : 0))).toISOString().slice(0, 10),
    open: 1000 + i, high: 1003 + i, low: 999 + i, close: 1002 + i,
    volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'TEST.L', name: 'Test', exchange: 'LSE', currency: 'GBP',
    history, historyCurrency: 'GBp', historySource: 'Fixture', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

function renderChart(mode: ExperienceMode) {
    return render(
        <ExperienceModeProvider mode={mode}>
            <CompanyTechnicalChart snapshot={snapshot} defaultRange="1A" />
        </ExperienceModeProvider>,
    );
}

describe('ficha: densidad real por nivel de detalle', () => {
    it('Simple: SMA/ADX, Fibonacci y señales técnicas plegados tras un toque', () => {
        renderChart('principiante');
        const detail = screen.getByText('Detalle técnico').closest('details');
        expect(detail).not.toBeNull();
        expect(detail).not.toHaveAttribute('open');
        for (const adx of screen.getAllByText(/ADX/)) {
            expect(adx.closest('details')).not.toBeNull();
        }
        expect(screen.getByText(/Niveles de retroceso/).closest('details')).not.toBeNull();
        const signals = screen.getAllByText('Señales técnicas');
        expect(signals.some((el) => el.closest('summary') !== null)).toBe(true);
        const link = screen.getByTestId('experience-level-link');
        expect(link).toHaveAttribute('data-experience-mode', 'principiante');
        expect(link).toHaveAttribute('href', '/settings/perfil#nivel');
        expect(link).toHaveTextContent('Simple');
    });

    it('Intermedio: métricas abiertas, Fibonacci y señales a un toque', () => {
        renderChart('intermedio');
        expect(screen.queryByText('Detalle técnico')).toBeNull();
        expect(screen.getAllByText(/ADX/).some((el) => el.closest('details') === null)).toBe(true);
        expect(screen.getByText(/Niveles de retroceso/).closest('details')).not.toBeNull();
        const signals = screen.getAllByText('Señales técnicas');
        expect(signals.some((el) => el.closest('summary') !== null)).toBe(true);
        expect(screen.getByTestId('experience-level-link')).toHaveTextContent('Intermedio');
    });

    it('Experto: todo el detalle técnico abierto, sin desplegables de nivel', () => {
        renderChart('avanzado');
        expect(screen.queryByText('Detalle técnico')).toBeNull();
        for (const adx of screen.getAllByText(/ADX/)) {
            expect(adx.closest('details')).toBeNull();
        }
        expect(screen.getByText(/Niveles de retroceso/).closest('details')).toBeNull();
        for (const signals of screen.getAllByText('Señales técnicas')) {
            expect(signals.closest('details')).toBeNull();
            expect(signals.closest('summary')).toBeNull();
        }
        const link = screen.getByTestId('experience-level-link');
        expect(link).toHaveAttribute('data-experience-mode', 'avanzado');
        expect(link).toHaveTextContent('Experto');
    });
});
