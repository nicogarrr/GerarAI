import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

/**
 * La landing vende el recorrido v1.5 (tesis viva + cartera reconciliada)
 * sin prometer rentabilidad: resultado → frase exacta → supuesto/peso →
 * decisión guardada, y extracto que cuadra posiciones y efectivo.
 */
describe('landing: recorrido tesis viva + cartera reconciliada', () => {
    it('cuatro pasos en orden, en es y en', () => {
        expect(Object.keys(es.journey.steps)).toEqual(['s1', 's2', 's3', 's4']);
        expect(Object.keys(en.journey.steps)).toEqual(['s1', 's2', 's3', 's4']);
        expect(es.journey.steps.s2.body).toMatch(/frase exacta del informe/);
        expect(es.journey.steps.s3.body).toMatch(/peso tiene en tu cartera/);
        expect(es.journey.steps.s3.body).toMatch(/Si el dato no basta/);
        expect(es.journey.steps.s4.body).toMatch(/decisión queda guardada/);
        expect(es.journey.steps.s4.body).toMatch(/solo lo hace evidencia nueva/);
    });

    it('cartera reconciliada: cuadra posiciones y efectivo, sin duplicar al reimportar', () => {
        expect(es.journey.portfolioBody).toMatch(/concilia posiciones y efectivo/);
        expect(es.journey.portfolioBody).toMatch(/diferencias se muestran/);
        expect(es.journey.portfolioBody).toMatch(/no duplica operaciones/);
        expect(en.journey.portfolioBody).toMatch(/reconciles positions and cash/);
    });

    it('disclaimer sin promesa de rentabilidad en ambos idiomas', () => {
        expect(es.journey.note).toMatch(/Investigación, no asesoramiento financiero/);
        expect(es.journey.note).toMatch(/no promete rentabilidad/);
        expect(en.journey.note).toMatch(/Research, not financial advice/);
        const all = JSON.stringify(es.journey) + JSON.stringify(en.journey);
        expect(all).not.toMatch(/rentabilidad garantizada|guaranteed returns|bate al mercado|beat the market|ganarás|you will earn/i);
    });

    it('la sección existe sin nav duplicada previa a la captura', () => {
        const src = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        expect(src).toContain('id="landing-journey"');
        expect(src).not.toContain('landing-tour-title');
        expect(es.journey.kicker).toBe('El recorrido');
    });
});
