import { describe, expect, it } from 'vitest';

import { PLANNED_PLAN_PRICES_EUR } from '@/lib/config/pricing';
import enAuth from '@/lib/i18n/messages/en/auth.json';
import en from '@/lib/i18n/messages/en/landing.json';
import esAuth from '@/lib/i18n/messages/es/auth.json';
import es from '@/lib/i18n/messages/es/landing.json';

/**
 * Precios previstos según el informe de competencia España (2026-12-12):
 * Free / Núcleo 9,99 €/mes o 99 €/año / Pro 19,99 €/mes o 199 €/año, sin
 * activar cobro. Antes la página decía Inversor 9 € y Pro 12 € sin opción
 * anual, y la etiqueta «El más elegido» inventaba una prueba social que no
 * existe. Este test pincha cifras, honestidad y disclaimer.
 */
describe('precios previstos (Free / Núcleo / Pro)', () => {
    it('las constantes son las del informe y el anual sale más barato que 12 meses', () => {
        expect(PLANNED_PLAN_PRICES_EUR).toEqual({
            free: { monthly: 0, annual: 0 },
            inversor: { monthly: 9.99, annual: 99 },
            pro: { monthly: 19.99, annual: 199 },
        });
        for (const plan of [PLANNED_PLAN_PRICES_EUR.inversor, PLANNED_PLAN_PRICES_EUR.pro]) {
            expect(plan.annual).toBeLessThan(plan.monthly * 12);
        }
    });

    it('el copy es-ES dice Núcleo 9,99/99 y Pro 19,99/199', () => {
        expect(es.precios.inversor.name).toBe('Núcleo');
        expect(es.precios.inversor.price).toBe('9,99 €');
        expect(es.precios.inversor.annualPrice).toBe('o 99 €/año');
        expect(es.precios.pro.price).toBe('19,99 €');
        expect(es.precios.pro.annualPrice).toBe('o 199 €/año');
        expect(es.precios.free.price).toBe('0 €');
        expect(esAuth.accessRequest.planInversor).toContain('9,99 €/mes o 99 €/año');
        expect(esAuth.accessRequest.planPro).toContain('19,99 €/mes o 199 €/año');
    });

    it('el copy en dice las mismas cifras', () => {
        expect(en.precios.inversor.price).toBe('€9.99');
        expect(en.precios.inversor.annualPrice).toBe('or €99/year');
        expect(en.precios.pro.price).toBe('€19.99');
        expect(en.precios.pro.annualPrice).toBe('or €199/year');
        expect(enAuth.accessRequest.planInversor).toContain('€9.99/month or €99/year');
        expect(enAuth.accessRequest.planPro).toContain('€19.99/month or €199/year');
    });

    it('sin prueba social inventada ni promesa de rentabilidad, con disclaimer', () => {
        expect(es.precios.popular).toBe('Recomendado para cartera real');
        expect(en.precios.popular).toBe('Recommended for a real portfolio');
        const all = JSON.stringify(es.precios) + JSON.stringify(en.precios);
        expect(all).not.toMatch(/más elegido|most chosen|rentabilidad garantizada|guaranteed returns|bate al mercado|beat the market/i);
        expect(es.precios.disclaimer).toMatch(/investigación, no asesoramiento financiero/);
        expect(es.precios.disclaimer).toMatch(/no promete rentabilidad/);
        expect(en.precios.disclaimer).toMatch(/research tool, not financial advice/);
        // IVA y «hoy no se cobra» junto a cada precio, no solo en la nota final.
        expect(es.precios.priceNote).toBe('+ IVA · hoy no se cobra');
        expect(en.precios.priceNote).toBe('+ VAT · nothing is charged today');
        // #9887: la nota del plan gratis dice «Sin coste · sin planes de
        // pago»; el «hoy no se cobra» vive solo en priceNote (línea de arriba).
        expect(es.precios.priceNoteFree).toBe('Sin coste · sin planes de pago');
        expect(en.precios.priceNoteFree).toBe('No cost · no paid plans');
        // El cobro sigue sin estar activo y la página lo dice.
        expect(es.precios.billingNote).toMatch(/El cobro no está activo/);
        expect(es.precios.lead).toMatch(/hoy no se cobra nada/);
    });

    it('Núcleo vende el recorrido v1.5: tesis viva y cartera reconciliada', () => {
        const features = Object.values(es.precios.inversor.features).join(' ');
        expect(features).toMatch(/Tesis viva/);
        expect(features).toMatch(/Cartera reconciliada/);
        expect(features).toMatch(/frase exacta de la fuente/);
    });
});
