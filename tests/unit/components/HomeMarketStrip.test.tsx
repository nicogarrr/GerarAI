import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ locale: 'es', result: null as unknown }));

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }) }));
vi.mock('@/lib/actions/market.actions', () => ({
    getMarketIndicesResult: async () => mocks.result,
}));

import HomeMarketStrip from '@/components/market/HomeMarketStrip';

const index = {
    symbol: '^GSPC',
    name: 'S&P 500',
    price: 5500.12,
    change: 67.8,
    changePercent: 1.25,
    unit: 'index' as const,
    priceAsOf: 1733000000,
};

describe('HomeMarketStrip', () => {
    beforeEach(() => {
        mocks.locale = 'es';
        mocks.result = { data: [index], error: null };
    });

    it('pinta nivel, variación y fecha de sesión sin inventar precio', async () => {
        mocks.result = {
            data: [index, { ...index, symbol: '^IXIC', name: 'Nasdaq', price: 0 }],
            error: null,
        };
        render(await HomeMarketStrip());

        expect(screen.getByText('S&P 500')).toBeTruthy();
        expect(screen.getByText('5.500,12 ptos.')).toBeTruthy();
        expect(screen.getByText('+1,25 %')).toBeTruthy();
        expect(screen.getByText('Sesión del 30 nov')).toBeTruthy();
        expect(screen.queryByText('Nasdaq')).toBeNull();
    });

    it('declara la fecha ausente en vez de rellenarla', async () => {
        mocks.result = { data: [{ ...index, priceAsOf: null }], error: null };
        render(await HomeMarketStrip());

        expect(screen.getByText('Fecha N/D')).toBeTruthy();
        expect(screen.getByText('+1,25 %')).toBeTruthy();
    });

    it('distingue un fallo del backend de una lista vacía', async () => {
        mocks.result = { data: [], error: new Error('sin red') };
        render(await HomeMarketStrip());

        expect(screen.getByText(/No se pudieron cargar los índices/)).toBeTruthy();
    });

    it('con el backend operativo y sin datos lo dice sin hablar de fallo', async () => {
        mocks.result = { data: [], error: null };
        render(await HomeMarketStrip());

        expect(screen.getByText('Sin datos de índices en este momento.')).toBeTruthy();
    });

    it('en inglés traduce el contexto y la fecha', async () => {
        mocks.locale = 'en';
        mocks.result = { data: [index], error: null };
        render(await HomeMarketStrip());

        expect(screen.getByText('Market')).toBeTruthy();
        expect(screen.getByText('Session Nov 30')).toBeTruthy();
        expect(screen.getByText('Open screener')).toBeTruthy();
    });
});
