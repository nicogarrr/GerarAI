/**
 * Catálogo compartido de presentación es-ES para ids internos de fuentes y
 * evidencia (F2): la búsqueda universal y el inventario de fuentes etiquetan
 * igual y nunca pintan ids en crudo (document_chunk, tier_1_regulatory...).
 */
import { describe, expect, it } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator('es');
const tEn = createTranslator('en');

import {
    entityTypeDisplay,
    evidenceStatusDisplay,
    sourceDisplay,
    sourceTierDisplay,
} from '@/lib/research/source-display';

describe('entityTypeDisplay', () => {
    it('document_chunk -> Fragmento de documento', () => {
        expect(entityTypeDisplay('document_chunk', t)).toBe('Fragmento de documento');
    });
    it('desconocido -> humanizado sin guiones bajos', () => {
        expect(entityTypeDisplay('nuevo_tipo', t)).toBe('nuevo tipo');
    });
});

describe('sourceTierDisplay', () => {
    it('tier_1_regulatory -> Regulador (T1)', () => {
        expect(sourceTierDisplay('tier_1_regulatory', t)).toBe('Regulador (T1)');
    });
    it('tier_unknown tiene etiqueta propia', () => {
        expect(sourceTierDisplay('tier_unknown', t)).toBe('Fuente desconocida');
    });
});

describe('evidenceStatusDisplay', () => {
    it('active -> Activa', () => {
        expect(evidenceStatusDisplay('active', t)).toBe('Activa');
    });
    it('desconocido -> humanizado', () => {
        expect(evidenceStatusDisplay('en_revision', t)).toBe('en revision');
    });
});

describe('sourceDisplay (regresión)', () => {
    it('sec -> SEC EDGAR; desconocido humanizado', () => {
        expect(sourceDisplay('sec', t)).toBe('SEC EDGAR');
        expect(sourceDisplay('otra_fuente', t)).toBe('otra fuente');
    });
});
