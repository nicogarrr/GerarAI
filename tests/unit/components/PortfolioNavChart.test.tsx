import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PortfolioNavChart from '@/components/portfolio/PortfolioNavChart';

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
        const { container } = render(<PortfolioNavChart data={data} positive currency="EUR" />);
        await waitFor(() => expect(container.querySelector('svg')).not.toBeNull());
    });
    it('A15: el gráfico se anuncia con resumen textual (inicio, fin, mínimo, máximo)', () => {
        render(<PortfolioNavChart data={data} positive currency="EUR" />);
        const chart = screen.getByRole('img');
        expect(chart.getAttribute('aria-label')).toContain('Gráfico del valor de la cartera');
        expect(chart.getAttribute('aria-label')).toContain('2026-10-01');
        expect(chart.getAttribute('aria-label')).toContain('2026-10-03');
    });
    it('a11y: la serie completa va en tabla sr-only (el tooltip es solo hover)', () => {
        render(<PortfolioNavChart data={data} positive currency="EUR" />);
        const table = screen.getByRole('table');
        expect(table.className).toContain('sr-only');
        expect(screen.getByRole('columnheader', { name: 'Fecha' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Valor' })).toBeTruthy();
        expect(screen.getByRole('rowheader', { name: '2026-10-02' })).toBeTruthy();
        expect(table.querySelectorAll('tbody tr')).toHaveLength(3);
    });
    it('la misma tabla se puede consultar sin hover y volver al gráfico sin cambiar la serie', () => {
        render(<PortfolioNavChart data={data} positive currency="EUR" />);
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
        expect(screen.getByRole('img')).toHaveAccessibleName(/2026-10-01/);
    });
    it('a11y: el SVG de Recharts no es un stop de Tab sin nombre', async () => {
        const { container } = render(<PortfolioNavChart data={data} positive currency="EUR" />);
        await waitFor(() => expect(container.querySelector('svg')).not.toBeNull());
        expect(container.querySelector('[tabindex="0"]')).toBeNull();
        expect(container.querySelector('[role="application"]')).toBeNull();
    });
    it('en positivo el trazo es teal y en negativo rojo', async () => {
        const up = render(<PortfolioNavChart data={data} positive />);
        await waitFor(() => expect(up.container.querySelector('linearGradient stop')).toHaveAttribute('stop-color', '#14b8a6'));
        up.unmount();
        const down = render(<PortfolioNavChart data={data} positive={false} />);
        await waitFor(() => expect(down.container.querySelector('linearGradient stop')).toHaveAttribute('stop-color', '#ef4444'));
    });
});
