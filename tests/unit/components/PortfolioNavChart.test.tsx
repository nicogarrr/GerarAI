import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PortfolioNavChart from '@/components/portfolio/PortfolioNavChart';
import { formatMarketDate } from '@/lib/format';

// El contrato accesible anuncia las fechas LOCALIZADAS (mismo formateador que
// la app), no el literal ISO del dato (rojos heredados asignados a UI-14).
const escapeRe = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const marketDay = (iso: string) => formatMarketDate(iso);

beforeEach(() => {
    // jsdom no mide layout. Recharts lee los tamaños del DOM directamente.
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(320);
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(200);
    vi.stubGlobal('ResizeObserver', class {
        private cb: ResizeObserverCallback;
        constructor(cb: ResizeObserverCallback) { this.cb = cb; }
        observe(target: Element) {
            this.cb([{ target, contentRect: { width: 320, height: 200 } } as ResizeObserverEntry], this as unknown as ResizeObserver);
        }
        unobserve() {}
        disconnect() {}
    });
});

afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

const data = [
    { date: '2026-10-01', value: 100_000 },
    { date: '2026-10-02', value: 101_500 },
    { date: '2026-10-03', value: 99_800 },
];

describe('PortfolioNavChart', () => {
    it('renderiza el gráfico de área con los puntos del NAV', async () => {
        const { container } = render(<PortfolioNavChart data={data} currency="EUR" />);
        await waitFor(() => expect(container.querySelector('svg')).not.toBeNull());
    });
    it('el primer dibujo de escritorio usa el ancho medido sin avisos de tamaño', async () => {
        vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(469);
        vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(156);
        const warn = vi.spyOn(console, 'warn');
        const { container } = render(<PortfolioNavChart data={data} currency="EUR" />);
        await waitFor(() => expect(container.querySelector('svg.recharts-surface')).toHaveAttribute('viewBox', '0 0 469 156'));
        expect(warn.mock.calls.flat().join(' ')).not.toMatch(/width\(-1\)|height\(-1\)|should be greater than 0/);
    });
    it('A15: el gráfico se anuncia con resumen textual (inicio, fin, mínimo, máximo)', () => {
        render(<PortfolioNavChart data={data} currency="EUR" />);
        const chart = screen.getByRole('img');
        expect(chart.getAttribute('aria-label')).toContain('Gráfico del valor de la cartera');
        expect(chart.getAttribute('aria-label')).toContain(marketDay('2026-10-01'));
        expect(chart.getAttribute('aria-label')).toContain(marketDay('2026-10-03'));
    });
    it('a11y: la serie completa va en tabla sr-only (el tooltip es solo hover)', () => {
        render(<PortfolioNavChart data={data} currency="EUR" />);
        const table = screen.getByRole('table');
        expect(table.className).toContain('sr-only');
        expect(screen.getByRole('columnheader', { name: 'Fecha' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Valor' })).toBeTruthy();
        expect(screen.getByRole('rowheader', { name: marketDay('2026-10-02') })).toBeTruthy();
        expect(table.querySelectorAll('tbody tr')).toHaveLength(3);
    });
    it('la misma tabla se puede consultar sin hover y volver al gráfico sin cambiar la serie', () => {
        render(<PortfolioNavChart data={data} currency="EUR" />);
        const button = screen.getByRole('button', { name: 'Ver tabla' });
        const table = screen.getByRole('table');
        expect(button).toHaveAttribute('aria-controls', table.id);
        expect(button).toHaveAttribute('aria-expanded', 'false');
        button.focus();
        fireEvent.click(button);
        expect(screen.getByRole('button', { name: 'Ver gráfico' })).toHaveFocus();
        expect(button).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByRole('region')).toHaveAttribute('tabindex', '0');
        expect(screen.getByRole('table')).toBe(table);
        expect(table).not.toHaveClass('sr-only');
        expect(table.querySelectorAll('tbody tr')).toHaveLength(3);
        expect(table).toHaveTextContent(/101\.500,00\s*€/);
        fireEvent.click(button);
        expect(button).toHaveFocus();
        expect(table).toHaveClass('sr-only');
        expect(screen.getByRole('img')).toHaveAccessibleName(new RegExp(escapeRe(marketDay('2026-10-01'))));
    });
    it('a11y: el SVG de Recharts no es un stop de Tab sin nombre', async () => {
        const { container } = render(<PortfolioNavChart data={data} currency="EUR" />);
        await waitFor(() => expect(container.querySelector('svg')).not.toBeNull());
        expect(container.querySelector('[tabindex="0"]')).toBeNull();
        expect(container.querySelector('[role="application"]')).toBeNull();
    });
    it('el texto y el trazo siguen el primer y último valor del periodo, no los extremos interiores', async () => {
        const { container, rerender } = render(<PortfolioNavChart data={data} />);
        const stop = () => container.querySelector('linearGradient stop');
        await waitFor(() => expect(stop()).toHaveAttribute('stop-color', 'rgb(239, 68, 68)'));
        expect(screen.getByText('Baja')).toBeVisible();

        rerender(<PortfolioNavChart data={data.slice(0, 2)} />);
        expect(stop()).toHaveAttribute('stop-color', 'rgb(20, 184, 166)');
        expect(screen.getByText('Sube')).toBeVisible();

        const flat = [...data.slice(0, 2), { ...data[2], value: data[0].value }];
        rerender(<PortfolioNavChart data={flat} />);
        expect(stop()).toHaveAttribute('stop-color', 'rgb(161, 161, 170)');
        expect(screen.getByText('Sin cambio')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }));
        expect(screen.getByText('Sin cambio')).toBeVisible();
        expect(screen.getAllByRole('rowheader')).toHaveLength(3);
    });
});
