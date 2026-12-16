import { describe, expect, it } from 'vitest';
import { hasEnglishMarks, hasSpanishMarks, hasWrongLanguageMarks, headlineLanguage, isTranslatable, isTranslatableFor } from '@/lib/news-language';

// Etiqueta del idioma de la fuente: el titular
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

    it('etiqueta EN un titular inglés sin marcas clásicas', () => {
        expect(headlineLanguage('Aston Martin Signs New Title Sponsor')).toBe('en');
        expect(isTranslatable('Aston Martin Signs New Title Sponsor')).toBe(true);
    });

    it('una traducción parcial conserva marcas y se descarta', () => {
        expect(hasEnglishMarks('Alibaba presenta new AI model para empresas')).toBe(true);
        expect(hasEnglishMarks('Alibaba presenta un nuevo modelo de IA')).toBe(false);
        expect(hasEnglishMarks('La empresa abre oficina en New York')).toBe(false);
    });

    it('isTranslatable sigue marcando el titular extranjero', () => {
        expect(isTranslatable('Nvidia cuts Jensen Huang salary to $1')).toBe(true);
        expect(isTranslatable('Inditex bate previsiones')).toBe(false);
    });
});

describe('regla por dirección (es/en)', () => {
    it('con destino en traduce lo español o no latino, no lo ya inglés', () => {
        expect(isTranslatableFor('Inditex bate las previsiones de 2026', 'en')).toBe(true);
        expect(isTranslatableFor('Η εταιρεία ανακοινώνει αποτελέσματα', 'en')).toBe(true);
        expect(isTranslatableFor('Apple reports earnings 2026', 'en')).toBe(false);
        expect(isTranslatableFor('Inditex bate las previsiones de 2026', 'es')).toBe(false);
        expect(isTranslatableFor('Apple reports earnings 2026', 'es')).toBe(true);
    });

    it('la puerta de salida rechaza marcas del idioma origen según el destino', () => {
        expect(hasWrongLanguageMarks('La empresa anuncia resultados', 'en')).toBe(true);
        expect(hasWrongLanguageMarks('The company announces results', 'en')).toBe(false);
        expect(hasWrongLanguageMarks('Apple sube after earnings', 'es')).toBe(true);
        expect(hasWrongLanguageMarks('La empresa anuncia resultados', 'es')).toBe(false);
    });
});

it('la tilde de un nombre propio no es señal española (revisor, fixtures)', () => {
    expect(isTranslatableFor('Telefónica shares rise after earnings report', 'en')).toBe(false);
    expect(hasWrongLanguageMarks('Telefónica rises after reporting results', 'en')).toBe(false);
    expect(hasSpanishMarks('Telefónica')).toBe(true); // sin marcas inglesas: criterio histórico
    expect(hasSpanishMarks('compañía')).toBe(true);
    expect(hasSpanishMarks('años')).toBe(true);
});
