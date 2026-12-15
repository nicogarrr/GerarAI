import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchQuotes = vi.hoisted(() => vi.fn());
vi.mock('@/lib/market/extended-quotes-fetch', () => ({ fetchExtendedQuotes: fetchQuotes }));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string, vars?: { symbol?: string }) => vars?.symbol ? `${key}:${vars.symbol}` : key,
    useFormat: () => ({ formatPercent: String, formatPrice: (value: number) => `price:${value}`, formatMarketDate: String }),
}));
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageMetadata: vi.fn() }));

import ComparadorPage from '@/app/(root)/comparador/page';
import { loadCompareStocks } from '@/lib/search/saved-stocks';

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
});
