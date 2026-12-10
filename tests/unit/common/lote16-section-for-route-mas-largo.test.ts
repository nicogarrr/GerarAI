import { describe, expect, it } from 'vitest';

import { sectionForRoute } from '@/lib/constants';

describe('lote 16: sectionForRoute elige el hub del prefijo MAS largo', () => {
    it('/inversores/canales cuelga de /knowledge, no del hub de /inversores (mata mutante de sort invertido)', () => {
        expect(sectionForRoute('/inversores/canales')).toBe('/knowledge');
    });

    it('subrutas del prefijo largo heredan su hub', () => {
        expect(sectionForRoute('/inversores/canales/agg')).toBe('/knowledge');
    });

    it('/inversores solo usa el hub de /inversores', () => {
        expect(sectionForRoute('/inversores')).not.toBe('/knowledge');
        expect(sectionForRoute('/inversores')).toBe(sectionForRoute('/inversores/'));
    });
});
