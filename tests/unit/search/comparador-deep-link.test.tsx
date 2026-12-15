import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchQuotes = vi.hoisted(() => vi.fn());
vi.mock('@/lib/market/extended-quotes-fetch', () => ({ fetchExtendedQuotes: fetchQuotes }));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string, vars?: { symbol?: string; feature?: string }) => vars?.symbol || vars?.feature ? `${key}:${vars.symbol ?? vars.feature}` : key,
    useFormat: () => ({ formatPercent: String, formatPrice: (value: number) => `price:${value}`, formatMarketDate: String }),
}));
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageMetadata: vi.fn() }));

import ComparadorPage from '@/app/(root)/comparador/page';
import { loadCompareStocks, saveCompareStocks } from '@/lib/search/saved-stocks';

const view = (symbols?: string | string[]) => ComparadorPage({ searchParams: Promise.resolve({ symbols }) });
const stockLink = (symbol: string) => screen.queryByRole('link', { name: `ui.compare.openPage:${symbol}` });

beforeEach(() => {
    localStorage.clear();
    fetchQuotes.mockReset().mockResolvedValue({});
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ data: {} }) })));
});

afterEach(() => vi.unstubAllGlobals());

describe('Comparador, enlaces de la misma ruta', () => {
    it('cambia columnas, cotizaciones y bandeja al navegar a otros símbolos', async () => {
        let finishOld: (data: Record<string, { price: number }>) => void = () => undefined;
        fetchQuotes.mockImplementation((symbols: string[]) => symbols[0] === 'AAPL'
            ? new Promise((resolve) => { finishOld = resolve; })
            : Promise.resolve({ NVDA: { price: 117 }, AMD: { price: 84 } }));
        const { rerender } = render(await view('AAPL,MSFT'));
        expect(stockLink('AAPL')).toBeVisible();
        expect(fetchQuotes).toHaveBeenCalledWith(['AAPL', 'MSFT']);

        rerender(await view('NVDA,AMD'));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        expect(stockLink('NVDA')).toBeVisible();
        expect(loadCompareStocks().map(({ symbol }) => symbol)).toEqual(['NVDA', 'AMD']);
        expect(await screen.findByText('price:117')).toBeVisible();
        await act(async () => { finishOld({ AAPL: { price: 254 } }); });
        expect(screen.queryByText('price:254')).not.toBeInTheDocument();
        expect(screen.getByText('price:117')).toBeVisible();
    });

    it('no vuelve a sembrar el mismo enlace normalizado tras una edición manual', async () => {
        const { rerender } = render(await view('AAPL,MSFT'));
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.remove:AAPL' }));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        rerender(await view(['aapl', 'MSFT', 'aapl']));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        rerender(await view());
        expect(stockLink('MSFT')).toBeVisible();
        expect(loadCompareStocks().map(({ symbol }) => symbol)).toEqual(['MSFT']);
    });

    it('deja ver el precio mientras espera valoración y recupera solo la fuente que falla', async () => {
        let resolveFirst: (response: { ok: boolean }) => void = () => undefined;
        const valuation = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }));
        valuation.mockResolvedValue({ ok: true, json: async () => ({ data: { AAPL: { health: { piotroski: { score: 8, evaluated: 9 } } } } }) });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockResolvedValue({ AAPL: { price: 254 } });
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('price:254')).toBeVisible();
        expect(screen.getByText('ui.compare.loading')).toBeVisible();
        await act(async () => { resolveFirst({ ok: false }); });
        expect(screen.getByRole('alert')).toHaveTextContent('ui.system.unavailable:ui.compare.fairValue');
        expect(screen.getByText('price:254')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.retry' }));
        expect(screen.getByText('price:254')).toBeVisible();
        expect(await screen.findByText('8/9')).toBeVisible();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(fetchQuotes).toHaveBeenCalledTimes(1);
        expect(valuation).toHaveBeenCalledTimes(2);
    });

    it('conserva la valoración al fallar los precios y reintenta solo el precio', async () => {
        const valuation = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ data: { AAPL: { health: { piotroski: { score: 7, evaluated: 9 } } } } }) });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockRejectedValueOnce(new Error('quote transport')).mockResolvedValue({ AAPL: { price: 254 } });
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('7/9')).toBeVisible();
        expect(screen.getByRole('alert')).toHaveTextContent('ui.system.unavailable:ui.compare.price');
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.retry' }));
        expect(screen.getByText('7/9')).toBeVisible();
        expect(await screen.findByText('price:254')).toBeVisible();
        expect(valuation).toHaveBeenCalledTimes(1);
        expect(fetchQuotes).toHaveBeenCalledTimes(2);
    });

    it('mantiene el aviso conjunto si fallan ambas fuentes', async () => {
        const valuation = vi.fn().mockResolvedValue({ ok: false });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockRejectedValue(new Error('quote transport'));
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('ui.compare.failed')).toBeVisible();
        expect(screen.getAllByRole('button', { name: 'ui.compare.retry' })).toHaveLength(1);
    });
});

describe('Comparador, vigencia de cotizaciones al editar la bandeja', () => {
    it('no recupera precios anteriores al volver a una selección que ya se había consultado', async () => {
        const requests: Array<(quotes: Record<string, { price: number }>) => void> = [];
        fetchQuotes.mockImplementation(() => new Promise((resolve) => { requests.push(resolve); }));
        render(await view('AAPL,MSFT'));
        await act(async () => { requests[0]({ AAPL: { price: 254 } }); });
        expect(screen.getByText('price:254')).toBeVisible();

        const original = loadCompareStocks();
        act(() => { saveCompareStocks(original.slice(0, 1)); });
        act(() => { saveCompareStocks(original); });
        expect(fetchQuotes.mock.calls.map(([symbols]) => symbols)).toEqual([
            ['AAPL', 'MSFT'], ['AAPL'], ['AAPL', 'MSFT'],
        ]);
        expect(screen.queryByText('price:254')).not.toBeInTheDocument();
        expect(screen.getByText('ui.compare.loading')).toBeVisible();

        await act(async () => { requests[1]({ AAPL: { price: 270 } }); });
        expect(screen.queryByText('price:270')).not.toBeInTheDocument();
        await act(async () => { requests[2]({ AAPL: { price: 280 } }); });
        expect(screen.getByText('price:280')).toBeVisible();
    });
});
