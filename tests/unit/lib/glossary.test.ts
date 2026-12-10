import { describe, expect, it } from 'vitest';

import { glossaryEntry, moatGlossaryKey, moatLabel } from '@/lib/glossary';
import { GLOSSARY_KEYS } from '@/lib/glossary-keys.generated';
import { createTranslator } from '@/lib/i18n/translate';

const esT = createTranslator('es');

describe('moatLabel', () => {
    it('traduce claves canónicas y cortas del backend', () => {
        expect(moatLabel('network_effects', esT)).toBe(glossaryEntry('moat_network_effects', esT).term.replace('Moat: ', ''));
        expect(moatLabel('brand', esT)).toBe(moatLabel('intangible_assets', esT));
        expect(moatLabel('scale', esT)).toBe(moatLabel('scale_economies', esT));
    });

    it('clave desconocida: fallback legible sin guiones bajos', () => {
        expect(moatLabel('custom_moat_type', esT)).toBe('custom moat type');
    });

    it('claves que coinciden con propiedades de Object no revientan', () => {
        for (const key of ['constructor', 'toString', 'hasOwnProperty', '__proto__']) {
            expect(() => moatLabel(key, esT)).not.toThrow();
            expect(moatLabel(key, esT)).toBe(key.replaceAll('_', ' '));
        }
    });

    it('todas las claves mapeadas existen en el glosario', () => {
        for (const key of Object.values(moatGlossaryKey)) {
            expect(GLOSSARY_KEYS[key]?.term).toBe(`glossary.${key}.term`);
            expect(glossaryEntry(key, esT).term).toMatch(/^Moat: /);
        }
    });
});
