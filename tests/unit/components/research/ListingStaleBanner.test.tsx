import { describe, expect, it, vi } from 'vitest';

let locale = 'es';
const listingStatus = vi.fn(() => ({ stale: false, message: '' }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (k: string) => k,
    getLocale: async () => locale,
    getFormat: async () => ({ formatMarketDate: (s: string) => s }),
}));
vi.mock('@/lib/research/listing-status', () => ({
    hasCurrentQuote: () => false,
    listingStatus: (...a: unknown[]) => (listingStatus as (...x: unknown[]) => unknown)(...a),
}));

import { ListingStaleBanner } from '@/components/research/ListingStaleBanner';

describe('ListingStaleBanner: priceAsOf como valor o como promesa', () => {
    it('una promesa de fecha se espera y llega resuelta a listingStatus', async () => {
        await ListingStaleBanner({ exchange: 'NYSE', priceAsOf: Promise.resolve('2026-12-03T21:00:00Z') });
        expect(listingStatus.mock.calls.at(-1)?.[1]).toBe('2026-12-03T21:00:00Z');
    });
    it('un valor directo sigue funcionando', async () => {
        await ListingStaleBanner({ exchange: 'NYSE', priceAsOf: '2026-12-02' });
        expect(listingStatus.mock.calls.at(-1)?.[1]).toBe('2026-12-02');
    });
    it('promesa que resuelve null = sin fecha (como antes si market falla)', async () => {
        await ListingStaleBanner({ exchange: 'NYSE', priceAsOf: Promise.resolve(null) });
        expect(listingStatus.mock.calls.at(-1)?.[1]).toBeNull();
    });
    it('con cotizacion que falla (rechaza) cuenta como sin cotizacion; con una que resuelve se pasa tal cual a hasCurrentQuote', async () => {
        await expect(ListingStaleBanner({ exchange: 'X', priceAsOf: null, quote: Promise.reject(new Error('x')) })).resolves.toBeNull();
        await expect(ListingStaleBanner({ exchange: 'X', priceAsOf: null, quote: Promise.resolve(null) })).resolves.toBeNull();
    });
    it('en ingles pasa un formateador de fecha; en espanol, ninguno', async () => {
        locale = 'en';
        await ListingStaleBanner({ exchange: 'X', priceAsOf: null });
        const fmt = listingStatus.mock.calls.at(-1)?.[5] as ((iso: string) => string) | undefined;
        expect(fmt?.('2026-01-02')).toBe('2026-01-02');
        locale = 'es';
        await ListingStaleBanner({ exchange: 'X', priceAsOf: null });
        expect(listingStatus.mock.calls.at(-1)?.[5]).toBeUndefined();
    });
    it('aviso solo si listingStatus dice stale', async () => {
        listingStatus.mockReturnValueOnce({ stale: true, message: 'sin cotizacion vigente' });
        const el = (await ListingStaleBanner({ exchange: 'X', priceAsOf: null })) as unknown as { props: { children: string } } | null;
        expect(el?.props.children).toBe('sin cotizacion vigente');
        expect(await ListingStaleBanner({ exchange: 'X', priceAsOf: null })).toBeNull();
    });
});
