import React from 'react';
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

import { ObjetivosFireCard } from '@/components/plan/ObjetivosFireCard';

const render = (patrimonio: number, aportacionMensualInicial: number) =>
    renderToStaticMarkup(
        <ObjetivosFireCard
            patrimonio={patrimonio}
            currency="EUR"
            aportacionMensualInicial={aportacionMensualInicial}
            horizonteAnosInicial={20}
            deviations={[]}
        />,
    );
const text = (markup: string) => markup.replace(/<[^>]*>/g, '|').replace(/\|+/g, '|');

describe('ObjetivosFireCard primera pantalla', () => {
    // Re-test 2026-12-20: sin plan, 0 €/mes encabezaba Plan con «91 años»
    // (horizonte 20) antes que la guía de creación. La conclusión útil es
    // cuánto habría que aportar para llegar en el horizonte elegido.
    it('con 0 €/mes no pinta los años absurdos: dice la aportación necesaria', () => {
        const markup = render(8_000, 0);
        const out = text(markup);
        expect(out).toMatch(/no llegas en 20 años/);
        expect(out).toMatch(/necesitarías .+\/mes/);
        expect(out).toContain('Más de 20');
        expect(out).not.toContain('Más de 100');
        // 89 años a la rentabilidad supuesta: ni en la cifra ni en escenarios.
        expect(out).not.toMatch(/\|89\|/);
        // La conclusión va antes que los cinco campos de supuestos.
        expect(markup.indexOf('objetivos-resumen')).toBeLessThan(markup.indexOf('<input'));
    });

    it('si la aportación llega dentro del horizonte lo dice con sus años', () => {
        const out = text(render(100_000, 2_000));
        expect(out).toMatch(/llegarías en 13 años, dentro de tu horizonte de 20 años/);
        expect(out).not.toContain('no llegas');
    });

    it('las tablas no fuerzan scroll horizontal en móvil', () => {
        const markup = renderToStaticMarkup(
            <ObjetivosFireCard
                patrimonio={100_000}
                currency="EUR"
                aportacionMensualInicial={500}
                horizonteAnosInicial={20}
                deviations={[{ label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 }]}
            />,
        );
        expect(markup).not.toContain('min-w-[480px]');
        expect(markup).not.toContain('min-w-[560px]');
        expect(markup).not.toContain('overflow-x-auto');
    });

    it('en /plan la tarjeta va tras el plan, no encabezando sin plan', () => {
        const page = readFileSync('app/(root)/plan/page.tsx', 'utf8');
        expect(page.indexOf('<PlanView')).toBeGreaterThan(-1);
        expect(page.indexOf('<PlanView')).toBeLessThan(page.indexOf('<ObjetivosFireCard'));
    });
});
