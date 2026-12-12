import { describe, expect, it } from 'vitest';
import { searchSpanishListings } from '@/lib/market/spanish-search';

// Equipo 3 busqueda (2026-12-12): casos medidos que devolvian (nada) en el
// listado local BME: erratas y palabras en otro orden. La politica de
// errata es la misma del master/SEC (≥5 letras, distancia 1 hasta 7, 2
// desde 8) y solo actua sin coincidencias literales.
describe('searchSpanishListings: erratas y orden de palabras', () => {
    const symbols = (q: string) => searchSpanishListings(q).map((r) => r.symbol);

    it('palabras en cualquier orden', () => {
        expect(symbols('santander banco')).toEqual(['SAN.MC']);
        expect(symbols('sabadell banco')).toEqual(['SAB.MC']);
        expect(symbols('energia acciona')).toEqual(['ANE.MC']);
        expect(symbols('caixa bank')).toEqual(['CABK.MC']);
    });

    it('errata en la palabra que identifica, tras generica', () => {
        expect(symbols('santader')).toEqual(['SAN.MC']);
        expect(symbols('Santanderr')).toEqual(['SAN.MC']);
        expect(symbols('inditx')).toEqual(['ITX.MC']);
        expect(symbols('telefnica')).toEqual(['TEF.MC']);
        expect(symbols('iberdrloa')).toEqual(['IBE.MC']);
        expect(symbols('repsoll')).toEqual(['REP.MC']);
    });

    it('sin candidata clara no inventa', () => {
        expect(symbols('xyzabc')).toEqual([]);
        expect(symbols('bancoo')).toEqual([]);
        expect(symbols('bbba')).toEqual([]);
    });

    it('lo literal no cambia: ticker, nombre y acentos', () => {
        expect(symbols('SAN.MC')).toEqual(['SAN.MC']);
        expect(symbols('telefónica')).toEqual(['TEF.MC']);
        expect(symbols('acciona')).toEqual(['ANA.MC', 'ANE.MC']);
        expect(symbols('banco')[0]).toBe('SAN.MC');
    });
});
