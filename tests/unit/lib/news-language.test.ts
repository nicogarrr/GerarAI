import { describe, expect, it } from 'vitest';
import { headlineLanguage, isTranslatable } from '@/lib/news-language';

// Etiqueta del idioma de la fuente (auditoría 8 hallazgo 9): el titular
// extranjero se etiqueta, no se traduce, y nunca se inventa un idioma.
describe('headlineLanguage', () => {
    it('detecta inglés por marcas claras', () => {
        expect(headlineLanguage('Nvidia cuts Jensen Huang salary to $1')).toBe('en');
        expect(headlineLanguage('Acme Wins Major NASA Contract For Lunar Satellites')).toBe('en');
    });

    it('no etiqueta como inglés un titular español', () => {
        expect(headlineLanguage('Inditex bate previsiones y sube en bolsa')).toBeNull();
        expect(headlineLanguage('La empresa anuncia un aumento de capital')).toBeNull();
    });

    it('no inventa idioma sin marcas (Title Case sin palabras inglesas)', () => {
        expect(headlineLanguage('Acme Presenta Resultados Trimestrales')).toBeNull();
    });

    it('isTranslatable sigue marcando el titular extranjero', () => {
        expect(isTranslatable('Nvidia cuts Jensen Huang salary to $1')).toBe(true);
        expect(isTranslatable('Inditex bate previsiones')).toBe(false);
    });
});
