import { describe, expect, it } from 'vitest';

import {
    createFormatters,
    formatFxPair,
    formatFxRate,
    formatYear,
    normalizeVisibleFormat,
} from '@/lib/format';

/**
 * Divisas legibles: el código crudo del proveedor («EURUSD=X») y la cifra
 * pelada sin unidad mezclaban formatos y dirección del cruce. El año de
 * ejercicio nunca lleva separador de miles.
 */
describe('formatFxPair', () => {
    it('EURUSD=X y EURUSD se leen EUR/USD', () => {
        expect(formatFxPair('EURUSD=X')).toBe('EUR/USD');
        expect(formatFxPair('EURUSD')).toBe('EUR/USD');
        expect(formatFxPair('eur/gbp')).toBe('EUR/GBP');
    });
    it('un ticker o código no ISO no se disfraza de cruce', () => {
        expect(formatFxPair('AAPL')).toBe('AAPL');
        expect(formatFxPair('XXXXXX=X')).toBe('XXXXXX=X');
        expect(formatFxPair('EUREUR=X')).toBe('EUREUR=X');
        expect(formatFxPair(null)).toBe('');
    });
});

describe('formatFxRate', () => {
    it('tipo con unidad y coma decimal es-ES', () => {
        expect(formatFxRate(1.1734, 'EURUSD=X')).toBe('1,1734 USD por 1 EUR');
        expect(formatFxRate(0.854, 'EUR/GBP', { digits: 3 })).toBe('0,854 GBP por 1 EUR');
        expect(formatFxRate(1.1734, 'EUR/USD', {}, undefined, 'en')).toBe('1.1734 USD per 1 EUR');
    });
    it('sin cifra o sin par válido es N/D, no una dirección inventada', () => {
        expect(formatFxRate(null, 'EUR/USD')).toBe('N/D');
        expect(formatFxRate(0, 'EUR/USD')).toBe('N/D');
        expect(formatFxRate(1.17, 'AAPL')).toBe('N/D');
    });
    it('createFormatters lo liga al locale', () => {
        const f = createFormatters('es');
        expect(f.formatFxPair?.('EURUSD=X')).toBe('EUR/USD');
        expect(f.formatFxRate?.(1.1734, 'EUR/USD')).toBe('1,1734 USD por 1 EUR');
    });
});

describe('normalizeVisibleFormat divisas y año', () => {
    it('cruce crudo en texto del backend', () => {
        expect(normalizeVisibleFormat('EURUSD=X sube')).toBe('EUR/USD sube');
        expect(normalizeVisibleFormat('XXXXXX=X sube')).toBe('XXXXXX=X sube');
    });
    it('año agrupado tras palabra de ejercicio, sin tocar conteos', () => {
        expect(normalizeVisibleFormat('informe fiscal 2.026')).toBe('informe fiscal 2026');
        expect(normalizeVisibleFormat('ejercicio 2.026')).toBe('ejercicio 2026');
        expect(normalizeVisibleFormat('2.026 posiciones')).toBe('2.026 posiciones');
    });
    it('formatYear sin separador', () => {
        expect(formatYear(2026)).toBe('2026');
        expect(formatYear('2026')).toBe('2026');
    });
});
