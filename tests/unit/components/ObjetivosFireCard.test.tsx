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
        expect(out).toMatch(/no se llega en 20 años/);
        expect(out).toMatch(/harían falta .+\/mes/);
        expect(out).toContain('Más de 20');
        expect(out).not.toContain('Más de 100');
        // 89 años a la rentabilidad supuesta: ni en la cifra ni en escenarios.
        expect(out).not.toMatch(/\|89\|/);
        // La conclusión va antes que los cinco campos de supuestos.
        expect(markup.indexOf('objetivos-resumen')).toBeLessThan(markup.indexOf('<input'));
    });

    it('si la aportación llega dentro del horizonte lo dice con sus años', () => {
        const out = text(render(100_000, 2_000));
        expect(out).toMatch(/se llegaría en 13 años, dentro del horizonte de 20 años/);
        expect(out).not.toContain('no se llega');
    });

    it('las tablas no fuerzan scroll horizontal en móvil', () => {
        const markup = renderToStaticMarkup(
            <ObjetivosFireCard
                patrimonio={100_000}
                currency="EUR"
                aportacionMensualInicial={500}
                horizonteAnosInicial={20}
                planGuardado
                aportacionGuardada
                horizonteGuardado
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

    // Re-test Plan 6/10 (2026-12-20): «sin plan configurado» y debajo un
    // objetivo de 600.000 € (default 24.000 € / 4 %) con 0 €/mes leído
    // como plan propio. Sin plan guardado manda la guía de creación
    // (PlanView) y esta tarjeta solo puede ser simulación etiquetada.
    it('sin plan guardado etiqueta cada bloque como simulación de ejemplo y no rebalancea', () => {
        const markup = renderToStaticMarkup(
            <ObjetivosFireCard
                patrimonio={8_000}
                currency="EUR"
                aportacionMensualInicial={0}
                horizonteAnosInicial={20}
                deviations={[{ label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 }]}
            />,
        );
        const out = text(markup);
        expect(out).toContain('Todavía no hay un plan guardado');
        expect(out).toContain('lo de abajo no es tu plan');
        // Resultado, supuestos y escenarios: etiqueta en cada bloque.
        for (const id of ['objetivos-etiqueta-resultado', 'objetivos-etiqueta-supuestos', 'objetivos-etiqueta-escenarios']) {
            expect(markup).toContain(`data-testid="${id}"`);
        }
        expect(out.split('Simulación sin guardar · valores de ejemplo').length - 1).toBe(3);
        expect(out).toContain('Aportación: valor de ejemplo, sin guardar');
        expect(out).toContain('Horizonte: valor de ejemplo, sin guardar');
        // Sin pesos objetivo guardados no hay rebalanceo que presentar.
        expect(out).not.toContain('Rebalanceo a pesos objetivo');
        expect(out).not.toContain('NVDA');
        // Ni posesivos que atribuyan el ejemplo a la persona.
        expect(out).not.toContain('tu horizonte');
    });

    it('con plan guardado las cifras parten de lo guardado y el rebalanceo se rotula como tal', () => {
        const markup = renderToStaticMarkup(
            <ObjetivosFireCard
                patrimonio={100_000}
                currency="EUR"
                aportacionMensualInicial={500}
                horizonteAnosInicial={20}
                planGuardado
                aportacionGuardada
                horizonteGuardado
                deviations={[{ label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 }]}
            />,
        );
        const out = text(markup);
        expect(out).not.toContain('Todavía no hay un plan guardado');
        expect(out).not.toContain('valores de ejemplo');
        expect(out).toContain('Simulación con tu aportación y tu horizonte guardados');
        expect(out).toContain('Aportación: la guardada en tu plan');
        expect(out).toContain('Horizonte: el guardado en tu plan');
        expect(out).toContain('Rebalanceo a pesos objetivo');
        expect(out).toContain('Pesos objetivo guardados en tu plan');
        expect(out).toContain('NVDA');
    });

    it('en /plan el origen guardado/ejemplo se pasa explícito y sin plan no viajan desviaciones', () => {
        const page = readFileSync('app/(root)/plan/page.tsx', 'utf8');
        expect(page).toContain("planGuardado={plan?.plan_exists === true}");
        expect(page).toContain('aportacionGuardada={');
        expect(page).toContain('horizonteGuardado={');
        expect(page).toContain("plan?.plan_exists === true && Array.isArray(drift.deviations)");
    });
});
