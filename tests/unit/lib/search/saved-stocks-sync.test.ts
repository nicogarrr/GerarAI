// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { replaceFavoriteStocks } from '@/lib/search/saved-stocks';
import { startSavedStocksSync } from '@/lib/search/saved-stocks-sync';

const { read, write } = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn() }));
vi.mock('@/lib/actions/saved-stocks.actions', () => ({ getSavedStocksSpec: read, updateSavedStocksSpec: write }));

function favorites(symbol: string) {
    replaceFavoriteStocks([{ symbol, name: symbol, exchange: '', type: 'Common Stock' }]);
}

let stop: (() => void) | undefined;
beforeEach(() => {
    vi.useFakeTimers();
    read.mockReset();
    write.mockReset().mockResolvedValue({ ok: true });
    localStorage.clear();
});
afterEach(() => {
    stop?.();
    stop = undefined;
    vi.useRealTimers();
});

describe('account sync requires a successful read', () => {
    it.each(['unavailable', 'reject', 'invalid'])('never writes after an %s read', async (mode) => {
        if (mode === 'reject') read.mockRejectedValue(new Error('offline'));
        else if (mode === 'invalid') read.mockResolvedValue({ status: 'loaded', spec: 'not a valid spec' });
        else read.mockResolvedValue({ status: 'unavailable' });
        favorites('AAPL');
        stop = startSavedStocksSync();
        await vi.advanceTimersByTimeAsync(1000);
        favorites('MSFT');
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).not.toHaveBeenCalled();
    });

    it('does not push changes before a pending read has resolved', async () => {
        let finish!: (result: unknown) => void;
        read.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
        stop = startSavedStocksSync();
        favorites('AAPL');
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).not.toHaveBeenCalled();
        finish({ status: 'loaded', spec: 'v1|F:MSFT|R:|C:' });
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).toHaveBeenCalledExactlyOnceWith('v1|F:AAPL,MSFT|R:|C:');
    });

    it('seeds an authenticated unset account and pushes later edits', async () => {
        read.mockResolvedValue({ status: 'empty' });
        favorites('AAPL');
        stop = startSavedStocksSync();
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).toHaveBeenCalledExactlyOnceWith('v1|F:AAPL|R:|C:');
        favorites('MSFT');
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).toHaveBeenLastCalledWith('v1|F:MSFT|R:|C:');
    });

    it('hydrates from SSR initialSpec without calling getSavedStocksSpec', async () => {
        favorites('AAPL');
        stop = startSavedStocksSync('v1|F:MSFT|R:|C:');
        await vi.advanceTimersByTimeAsync(1000);
        expect(read).not.toHaveBeenCalled();
        expect(write).toHaveBeenCalledExactlyOnceWith('v1|F:AAPL,MSFT|R:|C:');
    });

    it('skips mount GET and empty initial write when SSR initialSpec is null and local is empty', async () => {
        stop = startSavedStocksSync(null);
        await vi.advanceTimersByTimeAsync(1000);
        expect(read).not.toHaveBeenCalled();
        expect(write).not.toHaveBeenCalled();
        favorites('NVDA');
        await vi.advanceTimersByTimeAsync(1000);
        expect(write).toHaveBeenCalledExactlyOnceWith('v1|F:NVDA|R:|C:');
    });
});
