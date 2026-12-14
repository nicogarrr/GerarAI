import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';

import PortfolioAllocation from '@/components/portfolio/PortfolioAllocation';

const src = (p: string) => readFileSync(p, 'utf8');

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- fixture parcial: el componente solo lee symbol/value/flags
const holding = (symbol: string, value: number): any => ({
    symbol, value, cost: value, gain: 0, gainPercent: 0, valueMissing: false, fxMissing: false,
});

// Distribución compacta en barras (14-dic-2026, fuera el donut de 250px).
// El cerebro flotante tapaba controles en casi todas las páginas: ya no
// hay flotante (acceso en cabecera), así que el % usa el ancho completo
// sin reservar la franja md:pr-24.
describe('distribución /portfolio: barras compactas sin cerebro flotante', () => {
    it('guard: barras sin reserva, sin donut y GlobalBrain sin botón fijo', () => {
        const a = src('components/portfolio/PortfolioAllocation.tsx');
        expect(a).toContain('id="portfolio-allocation-legend" className="w-full space-y-1.5"');
        expect(a).not.toContain('md:pr-24');
        expect(a).not.toContain('PortfolioAllocationChart');
        expect(a).not.toContain('h-[250px]');
        const brain = src('components/brain/GlobalBrain.tsx');
        expect(brain).not.toContain('brain-fab');
        expect(brain).not.toContain('pointer-events-none fixed bottom-');
    });

    it('la lista pinta símbolos y porcentajes a ancho completo', () => {
        const { container } = render(<PortfolioAllocation holdings={[holding('AAA', 300), holding('BBB', 100)]} />);
        const legend = container.querySelector('#portfolio-allocation-legend')!;
        expect(legend.className).toContain('w-full');
        expect(legend.className).not.toContain('md:pr-24');
        expect(legend.textContent).toContain('AAA');
        expect(legend.textContent).toContain('75,0');
    });

    it('la fila de caja usa etiqueta, no enlace a research', () => {
        const { container } = render(<PortfolioAllocation holdings={[holding('AAA', 300)]} cash={120} />);
        const legend = container.querySelector('#portfolio-allocation-legend')!;
        expect(legend.querySelector('a')).not.toBeNull();
        expect(legend.textContent).toContain('AAA');
        expect(container.textContent).toContain('Caja');
    });
});
