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

describe('glosario de cifras clave (ayuda contextual)', () => {
    const KEY_FIGURES = ['valor_justo', 'deuda_neta', 'per', 'bpa', 'payout', 'dividend_yield', 'peso_cartera', 'ganancia_perdida', 'beta', 'capitalizacion', 'flujo_caja_libre'] as const;
    it('cada cifra clave tiene definición y fuente/fecha en es y en', () => {
        const enT = createTranslator('en');
        for (const key of KEY_FIGURES) {
            for (const tr of [esT, enT]) {
                const entry = glossaryEntry(key, tr);
                expect(entry.term.length, key).toBeGreaterThan(2);
                expect(entry.short.length, key).toBeGreaterThan(80);
                expect(entry.source?.length, key).toBeGreaterThan(40);
                expect(entry.term).not.toContain('glossary.');
            }
        }
    });
    it('deuda neta negativa se explica como más caja que deuda, en es y en', () => {
        expect(glossaryEntry('deuda_neta', esT).short).toContain('negativa = más caja que deuda');
        expect(glossaryEntry('deuda_neta', createTranslator('en')).short).toContain('negative = more cash than debt');
    });
    it('ninguna definición promete rentabilidad', () => {
        for (const key of KEY_FIGURES) {
            expect(glossaryEntry(key, esT).short.toLowerCase()).not.toMatch(/garantiza(r|mos)? (una )?rentabilidad|rentabilidad garantizada/);
        }
    });
});
