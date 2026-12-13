import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import { LocaleProvider } from '@/lib/i18n/client';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';

vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
vi.mock('@/lib/research/chart-events-fetch', () => ({ fetchChartEvents: vi.fn(() => new Promise(() => undefined)) }));
// The price records must still be readable when the optional canvas engine fails.
vi.mock('lightweight-charts', () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } }));

const history = Array.from({ length: 60 }, (_, i) => ({
    date: new Date(Date.UTC(2025, 10, 1 + i + (i >= 30 ? 10 : 0))).toISOString().slice(0, 10),
    open: i === 58 ? null : 1000 + i, high: 1003 + i, low: 999 + i, close: 1002 + i,
    volume: i === 59 ? 0 : i === 58 ? null : 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'TEST.L', name: 'Test', exchange: 'LSE', currency: 'GBP',
    history, historyCurrency: 'GBp', historySource: 'Fixture', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

describe('precio observado: alternativa al lienzo', () => {
    it('reutiliza las barras normalizadas sin duplicar la conversión y distingue cero, ausente e incompleta', () => {
        render(<CompanyTechnicalChart snapshot={snapshot} defaultRange="1A" />);
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        const button = screen.getByRole('button', { name: 'Ver tabla' });
        button.focus();
        fireEvent.click(button);
        expect(button).toHaveAttribute('aria-expanded', 'true');
        expect(button).toHaveFocus();
        const table = screen.getByRole('table', { name: /Precios observados en GBP/ });
        expect(document.getElementById(button.getAttribute('aria-controls')!)).toContainElement(table);
        expect(table.parentElement).toHaveAttribute('tabindex', '0');
        const rows = within(table).getAllByRole('row');
        expect(rows).toHaveLength(31);
        expect(within(rows[1]).getAllByRole('cell').map(cell => cell.textContent)).toEqual(['10,61', '0', '10,59', '10,62', '10,58']);
        expect(within(rows[2]).getAllByRole('cell').map(cell => cell.textContent)).toEqual(['10,60', 'N/D', 'N/D', 'N/D', 'N/D']);
        fireEvent.click(button);
        expect(button).toHaveFocus();
        expect(button).toHaveAttribute('aria-expanded', 'false');
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
    });

    it('recorre solo observaciones, sin rellenar fechas ni arrastrar la página de otro periodo', () => {
        render(<CompanyTechnicalChart snapshot={snapshot} defaultRange="1A" />);
        fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }));
        const page = screen.getByRole('combobox', { name: 'Tramo de precios' });
        const rows = () => screen.getAllByRole('rowheader').map(cell => cell.querySelector('time')?.dateTime);
        const first = rows();
        fireEvent.change(page, { target: { value: '1' } });
        expect([...first, ...rows()]).toEqual(history.map(bar => bar.date).reverse());
        fireEvent.click(screen.getByRole('button', { name: '1M' }));
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }));
        expect(rows()).toEqual(history.slice(-30).map(bar => bar.date).reverse());
        expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    });

    it('distinguishes intraday times in UTC and preserves sub-cent amounts in English', async () => {
        const bars = [0, 1].map(hour => ({
            date: '2026-01-01', timestamp: Date.UTC(2026, 0, 1, hour, 30) / 1000,
            close: 0.11, volume: -1,
        }));
        vi.mocked(getCompanyChartHistory).mockResolvedValueOnce({ bars, source: null, resolution: '60', currency: 'GBp' });
        render(<LocaleProvider locale="en"><CompanyTechnicalChart snapshot={snapshot} defaultRange="1D" /></LocaleProvider>);
        fireEvent.click(await screen.findByRole('button', { name: 'View table' }));
        const table = screen.getByRole('table', { name: /Observed prices in GBP/ });
        expect(table).toHaveTextContent('UTC');
        const dates = within(table).getAllByRole('rowheader');
        expect(dates[0]).toHaveTextContent(/Jan 1, 2026.*01:30/);
        expect(dates[1]).toHaveTextContent(/Jan 1, 2026.*00:30/);
        expect(within(table).getAllByText('0.0011')).toHaveLength(2);
        expect(within(table).getAllByText('N/A')).toHaveLength(2);
    });

    it('no ofrece precios de otro periodo si falla el histórico remoto', async () => {
        vi.mocked(getCompanyChartHistory).mockRejectedValueOnce(new Error('offline'));
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }));
        fireEvent.click(screen.getByRole('button', { name: '1D' }));
        await screen.findByRole('alert');
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Ver tabla' })).not.toBeInTheDocument();
    });
});
