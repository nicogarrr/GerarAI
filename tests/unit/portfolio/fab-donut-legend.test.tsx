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
// El % va a la derecha de cada fila: se conserva la reserva md:pr-24 para
// que nunca quede bajo el botón flotante del cerebro (franja de 80px).
describe('distribución /portfolio: barras compactas, % fuera de la franja del FAB', () => {
    it('guard: barras con reserva para la franja del FAB y sin donut', () => {
        const a = src('components/portfolio/PortfolioAllocation.tsx');
        expect(a).toContain('id="portfolio-allocation-legend" className="w-full space-y-1.5 md:pr-24"');
        expect(a).not.toContain('PortfolioAllocationChart');
        expect(a).not.toContain('h-[250px]');
        const fab = src('components/brain/GlobalBrain.tsx');
        expect(fab).toContain('right-[calc(1rem+env(safe-area-inset-right))]');
        expect(fab).toContain('h-12 w-12');
    });

    it('la lista lleva la reserva al DOM y pinta símbolos y porcentajes', () => {
        const { container } = render(<PortfolioAllocation holdings={[holding('AAA', 300), holding('BBB', 100)]} />);
        const legend = container.querySelector('#portfolio-allocation-legend')!;
        expect(legend.className).toContain('w-full');
        expect(legend.className).toContain('md:pr-24');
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
