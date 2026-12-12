import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// A16 accesibilidad (H8+H10 de A15): el donut de distribución es duplicado
// visual de su leyenda (símbolo y % en texto) y no debe anunciarse al lector
// de pantalla; el badge «EN» de titulares sin traducir era el único texto a
// 10px del barrido y sube a text-xs (12px, suelo legible de la app).

const read = (path: string) => readFileSync(path, 'utf8');

describe('A16: donut sin ruido y badge EN legible', () => {
    it('el donut de PortfolioAllocation va envuelto en aria-hidden', () => {
        const src = read('components/portfolio/PortfolioAllocation.tsx');
        expect(src).toContain('<div aria-hidden="true" className="h-full w-full">');
        expect(src.indexOf('aria-hidden="true"')).toBeLessThan(src.indexOf('<PortfolioAllocationChart'));
    });

    it('el PieChart no deja un focable dentro del aria-hidden', () => {
        // Recharts 3 activa accessibilityLayer por defecto: SVG con
        // tabIndex=0 y role=application. Dentro del aria-hidden del donut
        // eso es un focable oculto al lector (violación aria-hidden-focus).
        const src = read('components/portfolio/PortfolioAllocationChart.tsx');
        expect(src).toContain('<PieChart accessibilityLayer={false}>');
    });

    it('ningún titular de noticias pinta texto a 10px', () => {
        for (const path of ['components/research/NewsHeadline.tsx', 'components/research/ExternalNewsHeadline.tsx']) {
            expect(read(path), path).not.toContain('text-[10px]');
            expect(read(path), path).toContain('text-xs font-semibold uppercase');
        }
    });
});
