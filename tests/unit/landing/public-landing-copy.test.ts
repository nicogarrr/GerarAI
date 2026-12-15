import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

/** Valores del inglés en el orden de claves del castellano (como el compacto). */
function valuesInOrder(reference: unknown, translated: unknown): (string | null)[] {
    if (typeof reference === 'string') return [typeof translated === 'string' ? translated : null];
    const record = reference as Record<string, unknown>;
    const translatedRecord = (translated ?? {}) as Record<string, unknown>;
    return Object.entries(record).flatMap(([key, value]) => valuesInOrder(value, translatedRecord[key]));
}

describe('copy de acceso de la landing', () => {
    it('el CTA de alta abierta no promete tesis, precio ni aprobación', () => {
        expect(es.hero.ctaStart).toBe('Crear mi cuenta');
        expect(en.hero.ctaStart).toBe('Create my account');
        for (const cta of [es.hero.ctaStart, en.hero.ctaStart]) {
            expect(cta).not.toMatch(/tesis|thesis|precio|price|invitación|invite|aprobación|approval/i);
        }
    });

    it('la nota de acceso declara la aprobación real sin condiciones inventadas', () => {
        // QA 15-dic-2026: la portada debe decir lo mismo que /sign-up (alta
        // manual por tandas, sin plazo). Lo que sigue prohibido es prometer
        // condiciones no verificadas (precio, invitación, cobro).
        expect(es.product.access.note).toBe('El alta se aprueba manualmente, por tandas y sin plazo garantizado: te avisamos por email.');
        expect(en.product.access.note).toBe('Accounts are approved manually, in batches and with no guaranteed timeframe: we email you.');
        for (const note of [es.product.access.note, en.product.access.note]) {
            expect(note).not.toMatch(/precio|price|cobro|charge|invitación|invite-only/i);
        }
    });

    it('el hero dice en el primer pantallazo que no es bróker ni asesoramiento', () => {
        expect(es.hero.notBroker).toMatch(/No es un bróker ni asesoramiento financiero/);
        expect(es.hero.notBroker).toMatch(/no ejecuta órdenes/);
        expect(en.hero.notBroker).toMatch(/Not a broker and not financial advice/);
        expect(en.hero.notBroker).toMatch(/places no orders/);
        // Y se pinta bajo el CTA del hero, no solo en el pie.
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        const cta = landing.indexOf("t('landing.hero.ctaMethodology')");
        const line = landing.indexOf("t('landing.hero.notBroker')");
        const mockup = landing.indexOf('<LandingMockup />');
        expect(cta).toBeGreaterThan(-1);
        expect(line).toBeGreaterThan(cta);
        expect(line).toBeLessThan(mockup);
        expect(landing).not.toContain('landing-tour-title');
        expect(es.hero.accessNote).toMatch(/cuenta esté lista/);
        expect(en.hero.accessNote).toMatch(/account is ready/);
    });

    it('el inglés compacto conserva el CTA y la nota (paridad)', () => {
        const compact = JSON.parse(readFileSync('lib/i18n/messages/en.compact.json', 'utf8')) as Record<string, (string | null)[]>;
        expect(compact.landing).toEqual(valuesInOrder(es, en));
        expect(compact.landing).toContain('Create my account');
        expect(compact.landing).toContain('Accounts are approved manually, in batches and with no guaranteed timeframe: we email you.');
    });

    it('principiante: sin códigos crudos ni jerga sin explicar en portada y ejemplo', () => {
        // Auditoría principiante/móvil/públicas 15-dic-2026: la portada
        // pintaba «SIN_DATOS» y la ficha de ejemplo repetía el concepto
        // XBRL crudo en cada tarjeta; las tarjetas de producto soltaban
        // FIFO/DCA/13F/screeners sin explicarlos.
        expect(es.demoExample.noDataTag).toBe('Sin datos');
        expect(en.demoExample.noDataTag).toBe('No data');
        const features = JSON.stringify(es.product.features);
        expect(features).not.toMatch(/FIFO|13F|Screeners|insiders/);
        expect(es.product.features.plan.body).toMatch(/cada mes \(eso es el DCA\)/);
        expect(es.demoExample.dcfNote).not.toMatch(/WACC|FCF_n/);
        const ejemplo = readFileSync('app/(public)/ejemplo/page.tsx', 'utf8');
        expect(ejemplo).toContain('landing.demoExample.conceptDetails');
        expect(ejemplo).toContain('<details');
        expect(ejemplo).not.toContain('text-[11px]');
    });
});
