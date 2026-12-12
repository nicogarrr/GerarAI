import { describe, expect, it } from 'vitest';

import { isPricingPageEnabled, parsePricingPlanParam } from '@/lib/config/pricing';

describe('isPricingPageEnabled', () => {
    it('apagada por defecto: la página no existe para el usuario', () => {
        expect(isPricingPageEnabled({})).toBe(false);
        expect(isPricingPageEnabled({ PRICING_PAGE_ENABLED: '' })).toBe(false);
        expect(isPricingPageEnabled({ PRICING_PAGE_ENABLED: '0' })).toBe(false);
        expect(isPricingPageEnabled({ PRICING_PAGE_ENABLED: 'true' })).toBe(false);
    });

    it('solo se enciende con el flag exacto del dueño', () => {
        expect(isPricingPageEnabled({ PRICING_PAGE_ENABLED: '1' })).toBe(true);
        expect(isPricingPageEnabled({ PRICING_PAGE_ENABLED: ' 1 ' })).toBe(true);
    });
});

describe('parsePricingPlanParam (CTA de cada plan preselecciona ese plan)', () => {
    it('respeta el plan del CTA: gratis y pro no caen en Núcleo', () => {
        expect(parsePricingPlanParam('free')).toBe('free');
        expect(parsePricingPlanParam('pro')).toBe('pro');
        expect(parsePricingPlanParam('inversor')).toBe('inversor');
    });

    it('ausente, repetido o inventado cae al recomendado, nunca a un plan que el formulario no envía', () => {
        expect(parsePricingPlanParam(undefined)).toBe('inversor');
        expect(parsePricingPlanParam('enterprise')).toBe('inversor');
        expect(parsePricingPlanParam(['pro', 'free'])).toBe('pro');
        expect(parsePricingPlanParam([])).toBe('inversor');
    });
});
