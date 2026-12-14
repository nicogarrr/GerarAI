import { describe, expect, it } from 'vitest';
import {
    clearCompareStocks,
    loadCompareStocks,
    loadFavoriteStocks,
    parseSavedStocks,
    removeCompareStock,
    saveCompareStocks,
    toggleCompareStock,
    toggleFavoriteStock,
    toggleSavedStock,
    COMPARE_STOCKS_MAX,
    type SavedStock,
} from '@/lib/search/saved-stocks';

const stock = (symbol: string): SavedStock => ({
    symbol, name: `${symbol} Corp`, exchange: 'NASDAQ', type: 'Common Stock',
});

function fakeStorage() {
    const data = new Map<string, string>();
    return {
        data,
        getItem: (k: string) => data.get(k) ?? null,
        setItem: (k: string, v: string) => { data.set(k, v); },
        removeItem: (k: string) => { data.delete(k); },
    };
}

describe('favoritos y comparador persistentes', () => {
    it('parsea, deduplica y acota al máximo dado', () => {
        const raw = JSON.stringify([stock('san'), stock('SAN'), stock('AAPL'), stock('MSFT'), stock('NVDA'), stock('TEF')]);
        expect(parseSavedStocks(raw, COMPARE_STOCKS_MAX).map((r) => r.symbol))
            .toEqual(['SAN', 'AAPL', 'MSFT', 'NVDA']);
        expect(parseSavedStocks('no-json', 4)).toEqual([]);
        expect(parseSavedStocks(null, 4)).toEqual([]);
    });

    it('marcar pone delante, desmarcar quita, y el tope expulsa la más antigua', () => {
        let list: SavedStock[] = [];
        for (const symbol of ['AAPL', 'MSFT', 'NVDA', 'SAN']) {
            list = toggleSavedStock(list, stock(symbol), COMPARE_STOCKS_MAX);
        }
        expect(list.map((r) => r.symbol)).toEqual(['SAN', 'NVDA', 'MSFT', 'AAPL']);
        // Quinta empresa: entra y sale la más antigua de la bandeja.
        list = toggleSavedStock(list, stock('TEF'), COMPARE_STOCKS_MAX);
        expect(list.map((r) => r.symbol)).toEqual(['TEF', 'SAN', 'NVDA', 'MSFT']);
        list = toggleSavedStock(list, stock('SAN'), COMPARE_STOCKS_MAX);
        expect(list.map((r) => r.symbol)).toEqual(['TEF', 'NVDA', 'MSFT']);
    });

    it('favoritos y comparador persisten por separado y sobreviven a recargar', () => {
        const storage = fakeStorage();
        toggleFavoriteStock(stock('SAN'), storage);
        toggleCompareStock(stock('SAN'), storage);
        toggleCompareStock(stock('IBE'), storage);
        expect(loadFavoriteStocks(storage).map((r) => r.symbol)).toEqual(['SAN']);
        expect(loadCompareStocks(storage).map((r) => r.symbol)).toEqual(['IBE', 'SAN']);
        // Desmarcar el favorito no toca la bandeja.
        toggleFavoriteStock(stock('SAN'), storage);
        expect(loadFavoriteStocks(storage)).toEqual([]);
        expect(loadCompareStocks(storage).map((r) => r.symbol)).toEqual(['IBE', 'SAN']);
    });

    it('quitar, vaciar y sembrar desde deep-link respetan tope y dedup', () => {
        const storage = fakeStorage();
        saveCompareStocks([stock('AAPL'), stock('aapl'), stock('MSFT'), stock('NVDA'), stock('SAN'), stock('TEF')], storage);
        expect(loadCompareStocks(storage).map((r) => r.symbol)).toEqual(['AAPL', 'MSFT', 'NVDA', 'SAN']);
        removeCompareStock('msft', storage);
        expect(loadCompareStocks(storage).map((r) => r.symbol)).toEqual(['AAPL', 'NVDA', 'SAN']);
        clearCompareStocks(storage);
        expect(loadCompareStocks(storage)).toEqual([]);
        expect(storage.data.size).toBe(0);
    });

    it('un almacenamiento bloqueado no rompe el gesto', () => {
        const broken = {
            getItem: () => { throw new Error('bloqueado'); },
            setItem: () => { throw new Error('bloqueado'); },
            removeItem: () => { throw new Error('bloqueado'); },
        };
        expect(loadCompareStocks(broken)).toEqual([]);
        expect(toggleCompareStock(stock('AAPL'), broken).map((r) => r.symbol)).toEqual(['AAPL']);
    });
});
