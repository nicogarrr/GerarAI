import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

/**
 * Guardia del marco legal preparado para monetizar: las cláusulas de
 * cobro existen en ambos idiomas, dicen que no se cobra en la beta, nombran a
 * Stripe y el desistimiento, y ninguna página legal queda con
 * marcadores sin rellenar. Son borradores para dictamen, no textos
 * validados: la nota legal debe seguir diciendo que no es
 * asesoramiento jurídico.
 */
describe('legal preparado para monetización (borrador para dictamen)', () => {
    it('términos §11: precios del informe, beta sin cobro, Stripe y desistimiento', () => {
        expect(es.terminos.s11.p1).toMatch(/no cobraremos durante la beta/);
        expect(es.terminos.s11.p1).toMatch(/no hay planes de pago activos/);
        expect(es.terminos.s6.pPost).toMatch(/app final no se publicará como open source/);
        expect(en.terminos.s6.pPost).toMatch(/final app will not be published as open source/);
        expect(es.terminos.s11.p1).toMatch(/9,99 €\/mes o 99 €\/año/);
        expect(es.terminos.s11.p1).toMatch(/19,99 €\/mes o 199 €\/año/);
        expect(es.terminos.s11.p1).toMatch(/sin IVA/);
        expect(es.terminos.s11.p2).toMatch(/Stripe/);
        expect(es.terminos.s11.p2).toMatch(/desistimiento de 14 días/);
        expect(es.terminos.s11.p2).toMatch(/no asesoramiento financiero|herramienta de investigación/);
        expect(en.terminos.s11.p1).toMatch(/will not charge during the beta/);
        expect(en.terminos.s11.p2).toMatch(/14-day right of withdrawal/);
    });

    it('privacidad: Stripe solo cuando el cobro se active, sin tarjeta en GerarAI', () => {
        expect(es.privacidad.s4.paymentRest).toMatch(/cobro no está activo/);
        expect(es.privacidad.s4.paymentRest).toMatch(/no recibirá ni guardará tu número de tarjeta/);
        expect(es.privacidad.s5.billing).toMatch(/normativa fiscal/);
        expect(en.privacidad.s4.paymentRest).toMatch(/Billing is not active/);
    });

    it('cookies: solo técnicas, sin publicidad, consentimiento si cambia', () => {
        expect(es.cookies.s1.p).toMatch(/solo cookies técnicas necesarias/);
        expect(es.cookies.s2.i1).toMatch(/No usamos cookies de publicidad/);
        expect(es.cookies.s2.i3).toMatch(/consentimiento previo/);
        expect(en.cookies.s2.i1).toMatch(/do not use advertising/);
        expect(es.cookies.legalNote).toMatch(/no constituye asesoramiento jurídico/);
    });

    it('ninguna página legal pública contiene marcadores sin rellenar', () => {
        for (const file of [
            'app/(public)/privacidad/page.tsx',
            'app/(public)/terminos/page.tsx',
            'app/(public)/cookies/page.tsx',
        ]) {
            const source = readFileSync(path.join(process.cwd(), file), 'utf8');
            expect(source).not.toContain('[PENDIENTE]');
            expect(source).not.toContain('pendingClass');
        }
        const all = JSON.stringify(es.cookies) + JSON.stringify(es.terminos.s11);
        expect(all).not.toContain('[PENDIENTE]');
        expect(all).not.toMatch(/rentabilidad garantizada|asesoramiento financiero personalizado/i);
    });
});
