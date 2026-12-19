import { describe, expect, it } from 'vitest';
import { analystPrice, analystUpside, headerPriceOf } from '@/lib/research/analyst-upside';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

const q = (over: Partial<ExtendedQuote>) => ({ price: 31.29, currency: 'USD', status: 'en_vivo', ...over }) as ExtendedQuote;

describe('headerPriceOf', () => {
    it('devuelve precio y divisa de una cotización válida', () => {
        expect(headerPriceOf(q({}))).toEqual({ price: 31.29, currency: 'USD' });
    });
    it.each([
        ['null', null], ['undefined', undefined],
        ['no disponible', q({ status: 'unavailable' })],
        ['precio null', q({ price: null })], ['precio 0', q({ price: 0 })], ['precio negativo', q({ price: -1 })],
        ['precio NaN', q({ price: Number.NaN })], ['precio Infinity', q({ price: Number.POSITIVE_INFINITY })],
        ['sin divisa', q({ currency: null })], ['divisa inválida', q({ currency: 'US' })],
    ])('descarta %s', (_name, quote) => {
        expect(headerPriceOf(quote as ExtendedQuote | null | undefined)).toBeNull();
    });
});

describe('headerPriceOf: frescura de sesión', () => {
    // Lunes 2026-12-14 15:00 UTC = 10:00 ET, sesión abierta; el último
    // cierre exigible es el del viernes 2026-12-11.
    const now = Date.UTC(2026, 11, 14, 15, 0);
    it('una cotización del 20-nov no es el precio de hoy (MSFT)', () => {
        expect(headerPriceOf(q({ trading_date: '2026-11-20' }), now)).toBeNull();
        expect(headerPriceOf(q({ timestamp: Date.UTC(2026, 10, 20, 21, 0) / 1000 }), now)).toBeNull();
    });
    it('el cierre del viernes sigue valiendo el lunes', () => {
        expect(headerPriceOf(q({ trading_date: '2026-12-11' }), now)).toEqual({ price: 31.29, currency: 'USD' });
        expect(headerPriceOf(q({ trading_date: '2026-12-14' }), now)).toEqual({ price: 31.29, currency: 'USD' });
    });
});

describe('analystPrice: un solo precio', () => {
    it('ASTS: la cabecera (31,29) gana al precio de referencia del backend (30,82)', () => {
        expect(analystPrice('USD', 30.82, q({}))).toEqual({ price: 31.29, basis: 'header' });
    });
    it('sin cotización válida cae al precio de referencia', () => {
        expect(analystPrice('USD', 30.82, null)).toEqual({ price: 30.82, basis: 'reference' });
        expect(analystPrice('USD', 30.82, q({ status: 'unavailable' }))).toEqual({ price: 30.82, basis: 'reference' });
    });
    it('sin ninguno de los dos no hay precio (nunca 0 ni NaN)', () => {
        expect(analystPrice('USD', null, null)).toBeNull();
        expect(analystPrice('USD', 0, null)).toBeNull();
        expect(analystPrice('USD', Number.NaN, null)).toBeNull();
    });
    it('sin divisa declarada de los objetivos no se usa la cabecera', () => {
        expect(analystPrice(null, 30.82, q({}))).toEqual({ price: 30.82, basis: 'reference' });
        expect(analystPrice('', null, q({}))).toBeNull();
    });
    it('divisa distinta sin tipo de cambio: no mezcla USD con EUR, cae a la referencia', () => {
        expect(analystPrice('EUR', 28, q({ currency: 'USD' }))).toEqual({ price: 28, basis: 'reference' });
        expect(analystPrice('EUR', null, q({ currency: 'USD' }))).toBeNull();
    });
    it('peniques y libras se ajustan exacto: cabecera 2,50 GBP con objetivos en GBX = 250', () => {
        expect(analystPrice('GBX', 240, q({ price: 2.5, currency: 'GBP' }))).toEqual({ price: 250, basis: 'header' });
        expect(analystPrice('GBP', 2.4, q({ price: 250, currency: 'GBp' }))).toEqual({ price: 2.5, basis: 'header' });
        expect(analystPrice('GBX', 240, q({ price: 250, currency: 'GBp' }))).toEqual({ price: 250, basis: 'header' });
    });
});

describe('analystUpside', () => {
    it('con cabecera recalcula con un decimal: 40 frente a 31,29 = +27,8 % (el backend decía +29,8 %)', () => {
        expect(analystUpside(40, 29.8, { price: 31.29, basis: 'header' })).toBe(27.8);
    });
    it('con cabecera, objetivo por debajo del precio da recorrido negativo', () => {
        expect(analystUpside(25, null, { price: 31.29, basis: 'header' })).toBe(-20.1);
    });
    it('con cabecera y sin objetivo: null, no 0', () => {
        expect(analystUpside(null, 10, { price: 31.29, basis: 'header' })).toBeNull();
        expect(analystUpside(undefined, 10, { price: 31.29, basis: 'header' })).toBeNull();
        expect(analystUpside(Number.NaN, 10, { price: 31.29, basis: 'header' })).toBeNull();
    });
    it('con precio de referencia recalcula igual (la media del consenso no trae potencial) y sin precio usa el del backend', () => {
        expect(analystUpside(40, 29.8, { price: 30.82, basis: 'reference' })).toBe(29.8);
        expect(analystUpside(40, null, { price: 30.82, basis: 'reference' })).toBe(29.8);
        expect(analystUpside(40, 29.8, null)).toBe(29.8);
        expect(analystUpside(40, null, null)).toBeNull();
        expect(analystUpside(40, Number.NaN, null)).toBeNull();
    });
});

describe('analystUpside: banda de plausibilidad 0,2x-5x', () => {
    it('con cabecera, objetivo 12x/0,1x el precio no deriva %; bordes sí', () => {
        expect(analystUpside(600, null, { price: 50, basis: 'header' })).toBeNull();
        expect(analystUpside(5, null, { price: 50, basis: 'header' })).toBeNull();
        expect(analystUpside(250, null, { price: 50, basis: 'header' })).toBe(400);
        expect(analystUpside(10, null, { price: 50, basis: 'header' })).toBe(-80);
        // 400,04 % no entra redondeado a 400,0 %.
        expect(analystUpside(250.02, null, { price: 50, basis: 'header' })).toBeNull();
    });
    it('objetivo no positivo o precio roto: null', () => {
        expect(analystUpside(0, null, { price: 50, basis: 'header' })).toBeNull();
        expect(analystUpside(-10, null, { price: 50, basis: 'header' })).toBeNull();
        expect(analystUpside(40, null, { price: 0, basis: 'header' })).toBeNull();
        expect(analystUpside(40, null, { price: Number.POSITIVE_INFINITY, basis: 'header' })).toBeNull();
    });
    it('potencial del backend fuera de banda tampoco se pinta', () => {
        expect(analystUpside(600, 1100, { price: 50, basis: 'reference' })).toBeNull();
        expect(analystUpside(5, -90, null)).toBeNull();
        expect(analystUpside(250, 400, null)).toBe(400);
        expect(analystUpside(10, -80, null)).toBe(-80);
    });
});
