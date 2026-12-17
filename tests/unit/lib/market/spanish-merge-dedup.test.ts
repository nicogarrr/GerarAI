import { describe, expect, it } from 'vitest';
import { mergeSpanishListings, searchSpanishListings } from '@/lib/market/spanish-search';
import { EXCHANGE_LABEL_BY_SUFFIX } from '@/lib/market/search-coverage';

const row = (symbol: string, name: string) => ({
    symbol, name, exchange: 'BME', type: 'Common Stock', isInWatchlist: false,
}) as StockWithWatchlistStatus;

describe('mergeSpanishListings: un resultado por emisor', () => {
    it('SAN (master) y SAN.MC (local) no salen dos veces', () => {
        const out = mergeSpanishListings(
            'santander',
            [row('SAN.MC', 'BANCO SANTANDER, S.A.')],
            [row('SAN', 'BANCO SANTANDER, S.A.'), row('AAPL', 'Apple Inc')],
        );
        expect(out.map((r) => r.symbol)).toEqual(['SAN.MC', 'AAPL']);
    });

    it('ITX (razón social) e ITX.MC (Inditex) son una sola fila, la de BME', () => {
        for (const query of ['ITX', 'inditex', 'industria de diseño textil']) {
            const out = mergeSpanishListings(
                query,
                [row('ITX.MC', 'Inditex (Industria de Diseño Textil)')],
                [row('ITX', 'Industria de Diseño Textil SA')],
            );
            expect(out.map((r) => r.symbol)).toEqual(['ITX.MC']);
        }
        // Nombre comercial a secas en el desnudo: la identidad revisada funde.
        const out = mergeSpanishListings(
            'ITX',
            [row('ITX.MC', 'Inditex (Industria de Diseño Textil)')],
            [row('ITX', 'Inditex')],
        );
        expect(out.map((r) => r.symbol)).toEqual(['ITX.MC']);
    });

    it('TEF tecleado conserva el mercado correcto: TEF.MC, no el desnudo', () => {
        for (const query of ['TEF', 'telefonica', 'telefónica', 'telefonicas']) {
            const out = mergeSpanishListings(
                query,
                [row('TEF.MC', 'TELEFONICA, S.A.')],
                [row('TEF', 'Telefonica SA'), row('TEF.DE', 'Telefonica SA')],
            );
            expect(out.map((r) => r.symbol)).toEqual(['TEF.MC']);
        }
    });

    it('SAN tecleado también queda en SAN.MC', () => {
        const out = mergeSpanishListings(
            'SAN',
            [row('SAN.MC', 'BANCO SANTANDER, S.A.')],
            [row('SAN', 'Banco Santander SA')],
        );
        expect(out.map((r) => r.symbol)).toEqual(['SAN.MC']);
    });

    it('ALM y ALM.MC son emisores distintos y no se funden', () => {
        const out = mergeSpanishListings(
            'alm',
            [row('ALM.MC', 'ALMIRALL, S.A.')],
            [row('ALM', 'Almonty Industries')],
        );
        expect(out.map((r) => r.symbol)).toContain('ALM');
        expect(out.map((r) => r.symbol)).toContain('ALM.MC');
    });
});

describe('etiquetas de bolsa europeas', () => {
    it('sufijos europeos frecuentes tienen nombre, no el sufijo crudo', () => {
        expect(EXCHANGE_LABEL_BY_SUFFIX.WA).toBe('GPW Warsaw');
        expect(EXCHANGE_LABEL_BY_SUFFIX.IR).toBe('Euronext Dublin');
        expect(EXCHANGE_LABEL_BY_SUFFIX.AT).toBe('Athens Exchange');
        expect(EXCHANGE_LABEL_BY_SUFFIX.MC).toBe('BME');
    });
});

describe('searchSpanishListings: tildes y plurales', () => {
    it('«telefónicas» y «telefonicas» encuentran TEF.MC', () => {
        expect(searchSpanishListings('telefónicas').map((r) => r.symbol)).toEqual(['TEF.MC']);
        expect(searchSpanishListings('telefonicas').map((r) => r.symbol)).toEqual(['TEF.MC']);
    });

    it('«bancos santander» encuentra SAN.MC en singular indexado', () => {
        expect(searchSpanishListings('bancos santander').map((r) => r.symbol)).toEqual(['SAN.MC']);
    });
});
