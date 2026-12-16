import { describe, expect, it } from 'vitest';
import { fresherIndexPrice, mergeIndexPrices } from '@/lib/research/index-price';
import type { DatedChange } from '@/lib/market/dated-change';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

const fridayClose: DatedChange = {
    price: 100, currency: 'USD', change: 1, changePercent: 1.01,
    previousClose: 99, date: '2026-12-11', source: 'yfinance', registeredAt: null,
};
const mondayQuote = {
    status: 'ok', price: 103, currency: 'USD', trading_date: '2026-12-14',
    previous_close: 100, previous_close_date: '2026-12-11', source: 'yahoo',
} as unknown as ExtendedQuote;

describe('fresherIndexPrice: frescura coherente con Explorar/Mercados', () => {
    it('la sesión posterior sustituye al cierre del viernes con su fecha y variación', () => {
        const merged = fresherIndexPrice(fridayClose, mondayQuote);
        expect(merged?.price).toBe(103);
        expect(merged?.date).toBe('2026-12-14');
        expect(merged?.changePercent).toBeCloseTo(3);
    });
    it('misma sesión o anterior: manda el cierre oficial', () => {
        expect(fresherIndexPrice(fridayClose, { ...mondayQuote, trading_date: '2026-12-11' })).toBe(fridayClose);
        expect(fresherIndexPrice(fridayClose, { ...mondayQuote, trading_date: '2026-12-10' })).toBe(fridayClose);
    });
    it('divisa distinta o cotización no disponible: no se mezcla', () => {
        expect(fresherIndexPrice(fridayClose, { ...mondayQuote, currency: 'GBp' })).toBe(fridayClose);
        expect(fresherIndexPrice(fridayClose, { ...mondayQuote, status: 'unavailable' })).toBe(fridayClose);
        expect(fresherIndexPrice(fridayClose, null)).toBe(fridayClose);
    });
    it('sin cierre datado, la cotización fechada se publica sin variación inventada', () => {
        const merged = mergeIndexPrices({}, { TEST: { ...mondayQuote, previous_close: null } });
        expect(merged.TEST?.price).toBe(103);
        expect(merged.TEST?.changePercent).toBeNull();
    });
});

describe('previousDate: la sesión comparable viaja con la variación', () => {
    it('la cotización extendida declara contra qué sesión compara', () => {
        const merged = fresherIndexPrice(fridayClose, mondayQuote);
        expect(merged?.previousDate).toBe('2026-12-11');
    });
    it('sin cierre anterior comparable no se declara sesión previa', () => {
        const merged = mergeIndexPrices({}, { TEST: { ...mondayQuote, previous_close: null } });
        expect(merged.TEST?.previousDate).toBeNull();
    });
});
