import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToString } from 'react-dom/server';
import { LocaleProvider } from '@/lib/i18n/client';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

const { loadTechnicalChart, reloadPage } = vi.hoisted(() => ({ loadTechnicalChart: vi.fn(), reloadPage: vi.fn() }));
vi.mock('@/components/research/technical-chart-chunks', () => ({ loadTechnicalChart, CHART_LOAD_LIMIT_MS: 15_000 }));
vi.mock('@/lib/reload-page', () => ({ reloadPage }));

import { CompanyTechnicalWorkspace } from '@/components/research/CompanyTechnicalWorkspace';

const snapshot = { ticker: 'AAPL' } as CompanyMarketSnapshot;
const Chart = () => <div>fixture chart</div>;

describe('technical chart module loading', () => {
    beforeEach(() => { loadTechnicalChart.mockReset(); reloadPage.mockReset(); });

    it('reserves the chart frame without starting the client import in SSR', () => {
        const html = renderToString(<CompanyTechnicalWorkspace snapshot={snapshot} />);
        expect(html).toContain('h-[40rem]');
        expect(html).toContain('sm:h-[44rem]');
        expect(html).toContain('xl:h-[49rem]');
        expect(loadTechnicalChart).not.toHaveBeenCalled();
    });

    it('renders the chart after a successful browser import', async () => {
        loadTechnicalChart.mockResolvedValue({ default: Chart });
        render(<CompanyTechnicalWorkspace snapshot={snapshot} />);
        expect(await screen.findByText('fixture chart')).toBeVisible();
        expect(screen.queryByRole('button', { name: 'Recargar la página' })).not.toBeInTheDocument();
    });

    it('times out at 15s with a reload option, but still paints a late import', async () => {
        vi.useFakeTimers();
        try {
            let finish!: (module: { default: typeof Chart }) => void;
            loadTechnicalChart.mockReturnValue(new Promise(resolve => { finish = resolve; }));
            render(<CompanyTechnicalWorkspace snapshot={snapshot} />);
            await act(() => vi.advanceTimersByTimeAsync(14_999));
            expect(screen.getByRole('status', { name: 'Cargando gráfico de precio' })).toBeVisible();
            await act(() => vi.advanceTimersByTimeAsync(1));
            const reload = screen.getByRole('button', { name: 'Recargar la página' });
            expect(reload).toBeVisible();
            // Primera visita lenta: el módulo llega tras el límite y el
            // gráfico se pinta sin obligar a recargar la página.
            await act(async () => finish({ default: Chart }));
            expect(screen.getByText('fixture chart')).toBeVisible();
            expect(screen.queryByRole('button', { name: 'Recargar la página' })).not.toBeInTheDocument();
            expect(reloadPage).not.toHaveBeenCalled();
            expect(loadTechnicalChart).toHaveBeenCalledOnce();
        } finally { vi.useRealTimers(); }
    });

    it('shows an immediate, localized reload option when the import rejects', async () => {
        loadTechnicalChart.mockRejectedValue(new Error('old asset'));
        render(<LocaleProvider locale="en"><CompanyTechnicalWorkspace snapshot={snapshot} /></LocaleProvider>);
        expect(await screen.findByRole('button', { name: 'Reload the page' })).toBeVisible();
        expect(screen.getByRole('status')).toHaveTextContent('The chart could not load.');
    });
});
