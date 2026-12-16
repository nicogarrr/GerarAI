import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { LIVE_INDICES, type LiveMarketsResult, type LiveQuote } from '@/lib/market/live-quotes';

const mocks = vi.hoisted(() => ({ locale: 'es', getLiveMarketGroup: vi.fn() }));

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
    headers: async () => ({ get: () => null }),
}));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: mocks.getLiveMarketGroup }));

import HomeMarketStrip from '@/components/market/HomeMarketStrip';

const fetchedAt = Date.parse('2026-12-14T12:15:00Z');
const index: LiveQuote = {
    ...LIVE_INDICES.find((item) => item.symbol === '^GSPC')!,
    price: 5500.12,
    change: 67.8,
    changePercent: 1.25,
    timestamp: Date.parse('2026-12-11T17:45:00Z') / 1000,
    session: 'regular',
    currency: 'USD',
    exchangeName: null,
    instrumentType: null,
};
const nasdaq = { ...index, ...LIVE_INDICES.find((item) => item.symbol === '^IXIC')! };

function snapshot(quotes: (LiveQuote | null)[], at = fetchedAt): LiveMarketsResult {
    return { fetchedAt: at, groups: [{ key: 'indice', quotes }] };
}

describe('HomeMarketStrip', () => {
    beforeEach(() => {
        mocks.locale = 'es';
        mocks.getLiveMarketGroup.mockReset().mockResolvedValue(snapshot([index]));
    });

    it('muestra la única fuente visible y distingue la hora de consulta de la última sesión', async () => {
        render(await HomeMarketStrip());

        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledWith('indice');
        expect(screen.getByText('Fuente: Yahoo Finance · corte 14/12/2026 13:15 (Madrid)')).toBeVisible();
        expect(screen.getByRole('link', { name: 'Abrir mercado' })).toHaveAttribute('href', '/mercados');
        expect(screen.getByText('S&P 500')).toBeVisible();
        expect(screen.getByText('5.500,12 ptos.')).toBeVisible();
        expect(screen.getByText('+1,25 %')).toBeVisible();
        const cut = screen.getByTestId('market-row-freshness');
        expect(cut).toHaveTextContent('11/12/2026 18:45');
        expect(cut.querySelector('time')).toHaveAttribute('datetime', '2026-12-11T17:45:00.000Z');
    });

    it.each([['es', 'postmercado'], ['en', 'after-hours']])(
        'mantiene legibles nombre, fecha y sesión extendida en las columnas estrechas (%s)',
        async (locale, session) => {
            mocks.locale = locale;
            mocks.getLiveMarketGroup.mockResolvedValue(snapshot([{ ...nasdaq, session: 'post' }]));
            render(await HomeMarketStrip());

            const cut = screen.getByTestId('market-row-freshness');
            expect(cut).toHaveTextContent(`11/12/2026 18:45 ${session}`);
            expect(cut).not.toHaveClass('shrink-0');
            expect(screen.getByText('Nasdaq Composite')).not.toHaveClass('truncate');
        },
    );

    it('en inglés mantiene la misma fuente, el corte de Madrid y los destinos', async () => {
        mocks.locale = 'en';
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([{ ...index, timestamp: fetchedAt / 1000 - 60 }]));
        render(await HomeMarketStrip());

        expect(screen.getByText('Market')).toBeVisible();
        expect(screen.getByText('Source: Yahoo Finance · as of 14/12/2026 13:15 (Madrid)')).toBeVisible();
        expect(screen.getByTestId('market-row-freshness')).toHaveTextContent(/^13:14$/);
        expect(screen.getByText('5,500.12 pts.')).toBeVisible();
        expect(screen.getByRole('link', { name: 'Open screener' })).toHaveAttribute('href', '/screener');
    });

    it.each([null, -1, 0, Number.NaN, Number.MAX_VALUE, fetchedAt / 1000 + 1])(
        'no atribuye al proveedor una fecha ausente, inválida o posterior al corte (%s)',
        async (timestamp) => {
            mocks.getLiveMarketGroup.mockResolvedValue(snapshot([{ ...index, timestamp }]));
            render(await HomeMarketStrip());
            expect(screen.queryByTestId('market-row-freshness')).toBeNull();
            expect(screen.queryByText('+1,25 %')).toBeNull();
            expect(screen.queryByText('5.500,12 ptos.')).toBeNull();
            expect(screen.getByText(/No se pudieron cargar los índices/)).toBeVisible();
            expect(screen.queryByRole('list')).toBeNull();
        },
    );

    it.each([Number.NaN, 0, -1, Number.MAX_VALUE])('mantiene la fuente sin inventar el corte (%s)', async (at) => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([index], at));
        render(await HomeMarketStrip());
        expect(screen.getByText('Fuente: Yahoo Finance')).toBeVisible();
        expect(screen.queryByTestId('market-row-freshness')).toBeNull();
        expect(screen.queryByText('5.500,12 ptos.')).toBeNull();
        expect(screen.getByText(/No se pudieron cargar los índices/)).toBeVisible();
    });

    it('una fila sin fecha no oculta ni contamina las que sí tienen una sesión', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([index, { ...nasdaq, timestamp: null }]));
        render(await HomeMarketStrip());

        const sp = within(screen.getByText('S&P 500').closest('li')!);
        const ndq = within(screen.getByText('Nasdaq Composite').closest('li')!);
        expect(sp.getByText('5.500,12 ptos.')).toBeVisible();
        expect(sp.getByText('+1,25 %')).toBeVisible();
        expect(ndq.queryByText(/%|ptos\./)).toBeNull();
        expect(ndq.getByText('N/D')).toBeInTheDocument();
        expect(screen.queryByText(/No se pudieron cargar los índices/)).toBeNull();
    });

    it('distingue un fallo del proveedor de una respuesta sin índices', async () => {
        mocks.getLiveMarketGroup.mockRejectedValueOnce(new Error('sin red'));
        const { unmount } = render(await HomeMarketStrip());
        expect(screen.getByText(/No se pudieron cargar los índices/)).toBeVisible();
        unmount();

        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([]));
        render(await HomeMarketStrip());
        expect(screen.getByText('Sin datos de índices en este momento.')).toBeVisible();
    });

    it('no muestra como puntos precios no válidos ni instrumentos ajenos al índice', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            index,
            { ...nasdaq, price: 0 },
            { ...index, symbol: 'BTC', kind: 'divisa', unit: 'USD', price: 97000.5 },
            { ...index, symbol: '^DJI', unit: 'USD', price: 43210.8 },
        ]));
        render(await HomeMarketStrip());

        expect(screen.getAllByText(/ptos\./)).toHaveLength(1);
        expect(screen.getByText('5.500,12 ptos.')).toBeVisible();
        expect(screen.queryByText(/97\.000,50|43\.210,80/)).toBeNull();
        const row = screen.getByText('Nasdaq Composite').closest('li')!;
        expect(within(row).queryByText(/%|ptos\./)).toBeNull();
    });

    it('la variación ausente o no finita tiene texto y color neutros', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            { ...index, changePercent: null },
            { ...nasdaq, changePercent: Number.NaN },
        ]));
        render(await HomeMarketStrip());
        const missing = screen.getAllByText('Variación N/D');
        expect(missing).toHaveLength(2);
        for (const label of missing) expect(label.className).toContain('text-gray-500');
    });

    it('variación negativa en rojo con signo, y el cero sigue siendo un dato', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            { ...index, changePercent: -0.86 },
            { ...nasdaq, changePercent: 0 },
        ]));
        render(await HomeMarketStrip());
        expect(screen.getByText('-0,86 %').className).toContain('text-bad');
        expect(screen.getByText('0,00 %').className).toContain('text-gray-500');
        expect(screen.queryByText('Variación N/D')).toBeNull();
    });
});
