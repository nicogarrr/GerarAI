import { describe, expect, it } from 'vitest';
import { mergeSpanishListings } from '@/lib/market/spanish-search';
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
