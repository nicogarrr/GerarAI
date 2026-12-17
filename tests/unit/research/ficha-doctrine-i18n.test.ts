import { describe, expect, it } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

// Auditoría 6, hallazgo 15: los títulos de doctrina se pintaban con el
// placeholder literal «{NVDA}» porque las claves usaban {{ticker}} (doble
// llave) y el interpolador solo sustituye {ticker} (llave simple).
describe('Fuentes: títulos de doctrina con el ticker sustituido', () => {
    it('español: sin llaves literales y con el ticker dentro', () => {
        const t = createTranslator('es');
        expect(t('research.fichaDoctrineTitle', { ticker: 'NVDA' })).toBe('Qué dice la doctrina sobre NVDA');
        expect(t('research.fichaDoctrineEmpty', { ticker: 'NVDA' })).toBe('Sin principios aprobados sobre NVDA en la biblioteca.');
        expect(t('research.fichaAskLibraryTicker', { ticker: 'NVDA' })).toBe('Preguntar a la biblioteca sobre NVDA');
    });

    it('inglés: lo mismo, sin {{ticker}} residual', () => {
        const t = createTranslator('en');
        expect(t('research.fichaDoctrineTitle', { ticker: 'NVDA' })).toBe('What the doctrine says about NVDA');
        expect(t('research.fichaAskLibraryTicker', { ticker: 'NVDA' })).toBe('Ask the library about NVDA');
    });

    it('la sección de documentos ya no duplica el encabezado «Documentos»', () => {
        const es = createTranslator('es');
        const en = createTranslator('en');
        expect(es('research.fichaSecDocumentos')).toBe('Documentos y biblioteca');
        expect(en('research.fichaSecDocumentos')).toBe('Documents and library');
        // La clave antigua «research.fichaDocuments» ya no existe en la unión i18n:
        // el encabezado vigente no puede volver al literal duplicado.
        expect(es('research.fichaSecDocumentos')).not.toBe('Documentos');
        expect(en('research.fichaSecDocumentos')).not.toBe('Documents');
    });

});
