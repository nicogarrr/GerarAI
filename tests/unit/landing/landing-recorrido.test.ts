import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

describe('landing: recorrido tesis viva + cartera reconciliada', () => {
    it('remite a la evidencia y a la demo sin esconder el carácter ilustrativo', () => {
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        const english = readFileSync('app/(public)/en/page.tsx', 'utf8');
        expect(landing).toContain("t('landing.hero.productDemo')");
        expect(landing).toContain("t('landing.hero.ctaMethodology')");
        expect(english).toMatch(/Look at the evidence[\s\S]*filing, date and XBRL concept/);
        expect(english).toMatch(/Write the thesis[\s\S]*versioned as evidence arrives/);
    });

    it('cartera reconciliada: cuadra posiciones y efectivo, sin duplicar al reimportar', () => {
        expect(es.precios.inversor.features.f3).toMatch(/cuadra posiciones y efectivo/);
        expect(en.precios.inversor.features.f3).toMatch(/match positions and cash/);
        expect(readFileSync('README.md', 'utf8')).toMatch(/conciliación e idempotencia/);
        expect(readFileSync('README.en.md', 'utf8')).toMatch(/reconciliation and idempotent confirmation/);
    });

    it('un solo aviso legal en la landing, sin promesa de rentabilidad', () => {
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        expect(landing.match(/landing\.hero\.productDisclaimer/g)).toHaveLength(1);
        expect(es.hero.productDisclaimer).toMatch(/no es un bróker.*asesoramiento financiero.*ni promete rentabilidad/i);
        expect(en.hero.productDisclaimer).toMatch(/no financial advice/i);
        const hero = [es.hero.productTitle, es.hero.productSubtitle, en.hero.productTitle, en.hero.productSubtitle].join(' ');
        expect(hero).not.toMatch(/rentabilidad garantizada|guaranteed returns|bate al mercado|beat the market|ganarás|you will earn/i);
    });
});
