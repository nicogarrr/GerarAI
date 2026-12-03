import { describe, expect, it } from 'vitest';

import { isPricingPageEnabled } from '@/lib/config/pricing';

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
