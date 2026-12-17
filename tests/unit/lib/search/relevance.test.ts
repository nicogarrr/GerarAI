import { describe, expect, it } from 'vitest';

import { searchNameTokens, searchRelevanceRank } from '@/lib/search/relevance';
import { dedupeStocksBySymbol, rankSearchResults } from '@/lib/search/rank-search-results';

describe('searchRelevanceRank: la empresa exacta primero', () => {
    it('símbolo exacto manda, también con barra o guion de clase', () => {
        expect(searchRelevanceRank('BRK.B', 'Berkshire Hathaway', 'brk/b')).toBe(0);
        expect(searchRelevanceRank('SAN.MC', 'Banco Santander', 'san.mc')).toBe(0);
        expect(searchRelevanceRank('AAPL', 'Apple Inc', 'aapl')).toBe(0);
    });

    it('nombre exacto sin sufijo societario gana al prefijo de ticker', () => {
        // «ford» es Ford Motor, no un ticker que empieza por FOR.
        expect(searchRelevanceRank('F', 'Ford Motor Co', 'ford'))
            .toBeLessThan(searchRelevanceRank('FOR', 'Forestar Group', 'ford'));
        // «apple» es Apple Inc, no Apple Hospitality ni un símbolo APP*.
        expect(searchRelevanceRank('AAPL', 'Apple Inc', 'apple'))
            .toBeLessThan(searchRelevanceRank('APLE', 'Apple Hospitality REIT', 'apple'));
        expect(searchRelevanceRank('MSFT', 'Microsoft Corp', 'microsoft corporation')).toBe(1);
    });

    it('acentos y mayúsculas no cuentan', () => {
        expect(searchRelevanceRank('TEF', 'Telefonica SA', 'Telefónica')).toBe(1);
        expect(searchRelevanceRank('TEF', 'Telefónica, S.A.', 'TELEFONICA')).toBe(1);
    });

    it('plural español casa como palabra exacta, en los dos sentidos', () => {
        expect(searchRelevanceRank('TEF.MC', 'Telefonica SA', 'telefonicas')).toBe(1);
        expect(searchRelevanceRank('TEF.MC', 'Telefónica, S.A.', 'telefónicas')).toBe(1);
        expect(searchRelevanceRank('SAN.MC', 'Banco Santander SA', 'bancos')).toBe(2);
        expect(searchRelevanceRank('ANE.MC', 'Corporacion Acciona Energias Renovables SA', 'energia')).toBe(2);
        expect(searchRelevanceRank('XXX', 'Accion Energia', 'acciones')).toBe(2);
        // «acciones» no es Acciona: el plural no inventa coincidencias.
        expect(searchRelevanceRank('ANA.MC', 'Acciona SA', 'acciones')).toBe(7);
    });

    it('palabras en cualquier orden y con guion en el nombre', () => {
        expect(searchRelevanceRank('SAN', 'Banco Santander SA', 'banco santander')).toBe(1);
        expect(searchRelevanceRank('SAN', 'Banco Santander SA', 'santander banco')).toBe(3);
        expect(searchRelevanceRank('KO', 'Coca-Cola Co', 'coca cola')).toBe(1);
    });

    it('una palabra exacta dentro del nombre empata con el nombre que empieza por ella', () => {
        // El listado local (Banco Santander) no debe quedar tras Santander
        // Bank solo por la posición de la palabra: manda el orden fuente.
        expect(searchRelevanceRank('SAN', 'Banco Santander SA', 'santander'))
            .toBe(searchRelevanceRank('SNT', 'Santander Bank NA', 'santander'));
    });

    it('prefijo de símbolo antes que prefijo de palabra; difuso al final', () => {
        expect(searchRelevanceRank('NVDA', 'NVIDIA Corp', 'nvd'))
            .toBeLessThan(searchRelevanceRank('ZZZ', 'Nvda Holdings', 'nvd'));
        expect(searchRelevanceRank('GOOGL', 'Alphabet Inc', 'google')).toBe(7);
        expect(searchRelevanceRank('BBGI', 'Beasley Broadcast', 'zzzqqq')).toBe(7);
    });

    it('searchNameTokens pega siglas deletreadas y quita sufijos', () => {
        expect(searchNameTokens('Banco Santander, S.A.')).toEqual(['BANCO', 'SANTANDER']);
        expect(searchNameTokens('ASML Holding N.V.')).toEqual(['ASML']);
        expect(searchNameTokens('group')).toEqual(['GROUP']);
    });
});

describe('rankSearchResults y dedupe por entidad', () => {
    it('ordena por relevancia y es estable dentro del nivel', () => {
        const rows = [
            { symbol: 'FOR', name: 'Forestar Group' },
            { symbol: 'F', name: 'Ford Motor Co' },
            { symbol: 'ZZZ', name: 'Sin relación' },
            { symbol: 'FORDX', name: 'Otra' },
        ];
        expect(rankSearchResults('ford', rows).map((r) => r.symbol))
            .toEqual(['F', 'FORDX', 'FOR', 'ZZZ']);
        expect(rankSearchResults('', rows)).toEqual(rows);
    });

    it('«S.A.» y «SA» son el mismo emisor; «N.V.» y «NV» también', () => {
        const rows = [
            { symbol: 'SAN', name: 'Banco Santander SA' },
            { symbol: 'SAN.MC', name: 'Banco Santander, S.A.' },
            { symbol: 'ASML', name: 'ASML Holding NV' },
            { symbol: 'ASML.AS', name: 'ASML Holding N.V.' },
            { symbol: 'ALM', name: 'Almonty Industries' },
            { symbol: 'ALM.MC', name: 'Almirall SA' },
            { symbol: 'BRK.A', name: 'Berkshire Hathaway' },
            { symbol: 'BRK.B', name: 'Berkshire Hathaway' },
        ];
        expect(dedupeStocksBySymbol(rows).map((r) => r.symbol))
            .toEqual(['SAN', 'ASML', 'ALM', 'ALM.MC', 'BRK.A', 'BRK.B']);
    });

    it('ITX/ITX.MC y TEF/TEF.MC no salen dos veces en la paleta', () => {
        const rows = [
            { symbol: 'ITX', name: 'Industria de Diseño Textil SA' },
            { symbol: 'ITX.MC', name: 'Inditex (Industria de Diseño Textil)' },
            { symbol: 'TEF.MC', name: 'TELEFONICA, S.A.' },
            { symbol: 'TEF', name: 'Telefónica SA' },
        ];
        expect(dedupeStocksBySymbol(rows).map((r) => r.symbol)).toEqual(['ITX', 'TEF.MC']);
    });
});
