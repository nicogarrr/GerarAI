import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ locale: 'es', result: null as unknown }));

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }), headers: async () => ({ get: () => null }) }));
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
        // Fecha discreta junto al nombre, sin frases explicativas
        // (priceAsOf 1733000000 = 30 nov en zona de mercado).
        expect(screen.getByTestId('market-row-freshness')).toHaveTextContent('30 nov');
        expect(screen.queryByText(/Sesión|Actualizado|vela diaria/)).toBeNull();
        expect(screen.queryByText('Nasdaq')).toBeNull();
    });

    it('sin fecha no pinta nada en vez de rellenarla o declararla', async () => {
        mocks.result = { data: [{ ...index, priceAsOf: null }], error: null };
        render(await HomeMarketStrip());

        expect(screen.queryByText('Fecha N/D')).toBeNull();
        expect(screen.queryByTestId('market-row-freshness')).toBeNull();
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
        expect(screen.getByTestId('market-row-freshness')).toHaveTextContent('Nov 30');
        expect(screen.queryByText(/Session|Updated|daily candle/)).toBeNull();
        expect(screen.getByText('Open screener')).toBeTruthy();
    });

    it('un índice con unit usd se pinta como precio en dólares, no en puntos', async () => {
        mocks.result = { data: [{ ...index, symbol: 'BTC', name: 'Bitcoin', unit: 'usd', price: 97000.5 }], error: null };
        render(await HomeMarketStrip());

        const value = screen.getByText(/97\.000,50/);
        expect(value.textContent).toContain('$');
        expect(screen.queryByText(/ptos\./)).toBeNull();
    });

    it('declara la variación ausente (NaN o undefined), nunca la inventa', async () => {
        mocks.result = {
            data: [
                { ...index, changePercent: NaN },
                { ...index, symbol: '^IXIC', name: 'Nasdaq', changePercent: undefined },
            ],
            error: null,
        };
        render(await HomeMarketStrip());

        const missing = screen.getAllByText('Variación N/D');
        expect(missing).toHaveLength(2);
        // N/D va neutro «text-gray-500» (doc de changeToneClass en lib/format).
        for (const el of missing) expect(el.className).toContain('text-gray-500');
    });

    it('variación negativa en rojo con signo, y el cero no se cae a N/D', async () => {
        mocks.result = {
            data: [
                { ...index, changePercent: -0.86 },
                { ...index, symbol: '^IXIC', name: 'Nasdaq', changePercent: 0 },
            ],
            error: null,
        };
        render(await HomeMarketStrip());

        const negative = screen.getByText('-0,86 %');
        expect(negative.className).toContain('text-bad');
        // El cero redondeado se pinta neutro (changeToneClass) pero sigue siendo
        // un dato, no N/D.
        const zero = screen.getByText('0,00 %');
        expect(zero.className).toContain('text-gray-500');
        expect(screen.queryByText('Variación N/D')).toBeNull();
    });
});
