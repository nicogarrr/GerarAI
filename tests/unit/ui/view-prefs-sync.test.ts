// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { startViewPrefsSync } from '@/lib/ui/view-prefs-sync';

const { read, write } = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn() }));
vi.mock('@/lib/actions/view-prefs.actions', () => ({
    getViewPrefsSpec: read,
    updateViewPrefsSpec: write,
}));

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

describe('startViewPrefsSync', () => {
    it('hydrates from SSR initialSpec without firing getViewPrefsSpec on mount', async () => {
        stop = startViewPrefsSync('v1|cols-screener=sector');
        await vi.advanceTimersByTimeAsync(1000);
        expect(read).not.toHaveBeenCalled();
        expect(localStorage.getItem('cols:screener')).toBe(JSON.stringify(['sector']));
        expect(write).not.toHaveBeenCalled();
    });

    it('skips mount GET and empty write when SSR initialSpec is null and local is empty', async () => {
        stop = startViewPrefsSync(null);
        await vi.advanceTimersByTimeAsync(1000);
        expect(read).not.toHaveBeenCalled();
        expect(write).not.toHaveBeenCalled();
    });

    it('falls back to getViewPrefsSpec when initialSpec is omitted', async () => {
        read.mockResolvedValue('v1|cols-watchlist=pe');
        stop = startViewPrefsSync();
        await vi.advanceTimersByTimeAsync(1000);
        expect(read).toHaveBeenCalledTimes(1);
        expect(localStorage.getItem('cols:watchlist')).toBe(JSON.stringify(['pe']));
    });
});
