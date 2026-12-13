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

    it('la nota de acceso explica alta o solicitud sin condiciones inventadas', () => {
        expect(es.product.access.note).toBe('La pantalla de acceso indica si el alta está abierta o requiere solicitud.');
        expect(en.product.access.note).toBe('The access page shows whether sign-up is open or requires a request.');
        for (const note of [es.product.access.note, en.product.access.note]) {
            expect(note).not.toMatch(/aprobación manual|manually approved|precio|price|cobro|charge|invitación|invite-only/i);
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
        expect(compact.landing).toContain('The access page shows whether sign-up is open or requires a request.');
    });
});
