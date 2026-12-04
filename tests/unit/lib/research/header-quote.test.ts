import { describe, expect, it, vi } from 'vitest';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { headerQuoteFromMarket, priceAsOfFromMarket } from '@/lib/research/header-quote';

const snap = (over: Record<string, unknown> = {}) => ({ ticker: 'KO', exchange: 'NYSE', currency: 'USD', quote: { price: 60, priceAsOf: '2026-12-03T21:00:00Z' }, ...over }) as unknown as CompanyMarketSnapshot;
const q = { status: 'live' } as unknown as ExtendedQuote;

describe('headerQuoteFromMarket', () => {
    it('pide la cotizacion con el simbolo del listado cuando el market llega', async () => {
        const read = vi.fn(async (_symbol: string) => q);
        await expect(headerQuoteFromMarket(Promise.resolve(snap()), read)).resolves.toBe(q);
        expect(read).toHaveBeenCalledTimes(1);
        expect(read.mock.calls[0]?.[0]).toBe('KO');
    });
    it('no lanza la lectura hasta que el market llega', async () => {
        let release!: (s: CompanyMarketSnapshot) => void;
        const read = vi.fn(async (_symbol: string) => q);
        const p = headerQuoteFromMarket(new Promise<CompanyMarketSnapshot>((r) => { release = r; }), read);
        await Promise.resolve();
        expect(read).not.toHaveBeenCalled();
        release(snap());
        await p;
        expect(read).toHaveBeenCalledTimes(1);
    });
    it('market caido => null y no se lee nada (sin precio inventado, sin rechazo)', async () => {
        const read = vi.fn(async (_symbol: string) => q);
        await expect(headerQuoteFromMarket(Promise.reject(new Error('caido')), read)).resolves.toBeNull();
        expect(read).not.toHaveBeenCalled();
    });
    it('listado sin bolsa ni divisa (null): sin simbolo verificado => null y no se lee (nunca el ticker pelado)', async () => {
        const read = vi.fn(async (_symbol: string) => q);
        await expect(headerQuoteFromMarket(Promise.resolve(snap({ exchange: null, currency: null })), read)).resolves.toBeNull();
        expect(read).not.toHaveBeenCalled();
    });
    it('fallo de la lectura => null', async () => {
        await expect(headerQuoteFromMarket(Promise.resolve(snap()), () => Promise.reject(new Error('x')))).resolves.toBeNull();
    });
});

describe('priceAsOfFromMarket', () => {
    it('devuelve la fecha de la cotizacion', async () => {
        await expect(priceAsOfFromMarket(Promise.resolve(snap()))).resolves.toBe('2026-12-03T21:00:00Z');
    });
    it('sin cotizacion en el market => null', async () => {
        await expect(priceAsOfFromMarket(Promise.resolve(snap({ quote: null })))).resolves.toBeNull();
    });
    it('market caido => null (no rechaza)', async () => {
        await expect(priceAsOfFromMarket(Promise.reject(new Error('caido')))).resolves.toBeNull();
    });
});
