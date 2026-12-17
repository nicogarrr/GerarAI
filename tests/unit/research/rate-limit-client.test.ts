import { afterEach, expect, it, vi } from 'vitest';
vi.mock('@/lib/auth/research-identity', () => ({
    normalizeResearchBody: async (body: unknown) => ({ body }),
    researchIdentityHeaders: async () => ({}),
}));
import { readSnapshotBatches, recoverVisibleSnapshots } from '@/lib/research/load-snapshots';
import { fetchInBatches } from '@/lib/research/snapshots';
import { getResearchCompanySnapshots } from '@/lib/actions/research.actions';
import { getHomeOpportunities } from '@/lib/actions/home-overview.actions';
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
import { requestSignal, researchRequest } from '@/lib/research/client';
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
it('preserves Retry-After from the final GET 429 after its existing single retry', async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn()
        .mockResolvedValueOnce(new Response('{"detail":"Rate limit exceeded"}', { status: 429, headers: { 'Retry-After': '1' } }))
        .mockResolvedValueOnce(new Response('{"detail":"Rate limit exceeded"}', { status: 429, headers: { 'Retry-After': '120' } }));
    vi.stubGlobal('fetch', fetcher);
    const result = researchRequest('/api/companies/MSFT/snapshot').catch(error => error);
    await vi.advanceTimersByTimeAsync(1000);
    const error = await result;
    expect(error).toMatchObject({ statusCode: 429, cause: { path: '/api/companies/MSFT/snapshot', retryAfterSeconds: 120 } });
    expect(fetcher).toHaveBeenCalledTimes(2);
});
it('adds safe cooldown metadata when a non-retried request returns 429 without a header', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('not JSON', { status: 429 }));
    vi.stubGlobal('fetch', fetcher);
    await expect(researchRequest('/api/test', { method: 'POST' })).rejects.toMatchObject({ statusCode: 429, cause: { retryAfterSeconds: 60 } });
    expect(fetcher).toHaveBeenCalledOnce();
});

it('can hand 429 straight to the page and still retry a short 503', async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn()
        .mockResolvedValueOnce(new Response('{"detail":"Rate limit exceeded"}', { status: 429, headers: { 'Retry-After': '7' } }))
        .mockResolvedValueOnce(new Response('{"detail":"Busy"}', { status: 503, headers: { 'Retry-After': '1' } }))
        .mockResolvedValueOnce(new Response('{"screener":[]}'));
    vi.stubGlobal('fetch', fetcher);
    const options = { retryOnRateLimit: false, retryOnBusy503: true };
    await expect(researchRequest('/api/screeners/real', options)).rejects.toMatchObject({ statusCode: 429, cause: { retryAfter: '7' } });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const result = researchRequest('/api/screeners/real', options);
    await vi.advanceTimersByTimeAsync(1_000);
    await expect(result).resolves.toEqual({ screener: [] });
    expect(fetcher).toHaveBeenCalledTimes(3);
});

it('Inicio still retries a short 429 once and uses the successful cold response', async () => {
    vi.useFakeTimers();
    const throttled = new Response('{"detail":"Rate limit exceeded"}', { status: 429, headers: { 'Retry-After': '1' } });
    const success = new Response('{"screener":[]}');
    const fetcher = vi.fn().mockResolvedValueOnce(throttled).mockResolvedValueOnce(success);
    vi.stubGlobal('fetch', fetcher);
    // Real Inicio action → real screener wrapper → real research client.
    const result = getHomeOpportunities({ marketCapMoreThan: 5e9, limit: 22, candidateLimit: 4 }).catch(error => error);
    await vi.advanceTimersByTimeAsync(0);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(await result).toEqual([]);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(fetcher.mock.calls.map(([url]) => new URL(String(url)).pathname)).toEqual(['/api/screeners/real', '/api/screeners/real']);
});

it('fallback signal composition still aborts while the caller waits to retry', () => {
    const descriptor = Object.getOwnPropertyDescriptor(AbortSignal, 'any');
    Object.defineProperty(AbortSignal, 'any', { configurable: true, value: undefined });
    try {
        const external = new AbortController();
        const combined = requestSignal(external.signal, 10_000);
        external.abort('cancelled');
        expect(combined.aborted).toBe(true);
        expect(combined.reason).toBe('cancelled');
        expect(requestSignal(external.signal, 10_000).aborted).toBe(true);
        const timeout = new AbortController();
        vi.spyOn(AbortSignal, 'timeout').mockReturnValue(timeout.signal);
        const other = new AbortController();
        const timed = requestSignal(other.signal, 10_000);
        timeout.abort('timeout');
        expect(timed.reason).toBe('timeout');
        expect(requestSignal(other.signal, 10_000).aborted).toBe(true);
    } finally {
        if (descriptor) Object.defineProperty(AbortSignal, 'any', descriptor);
        else Reflect.deleteProperty(AbortSignal, 'any');
        vi.restoreAllMocks();
    }
});

it('the visible single-snapshot fallback passes its budget and never retries 429', async () => {
    const { readVisibleSnapshotFallback } = await import('@/lib/research/snapshot-fallback');
    const controller = new AbortController();
    const fetcher = vi.fn().mockResolvedValue(new Response('{"detail":"Rate limit exceeded"}', { status: 429, headers: { 'Retry-After': '1' } }));
    vi.stubGlobal('fetch', fetcher);
    await expect(readVisibleSnapshotFallback('BT/A', controller.signal, 2500)).rejects.toMatchObject({ statusCode: 429 });
    expect(fetcher).toHaveBeenCalledOnce();
    expect(fetcher.mock.calls[0]?.[0]).toMatch(/\/api\/companies\/BT%2FA\/snapshot$/);
    const init = fetcher.mock.calls[0]?.[1];
    expect(init).not.toHaveProperty('retryOnRateLimit');
    controller.abort();
    expect(init.signal.aborted).toBe(true);
});

it('does not count a lean or truncated single response as recovered', async () => {
    const { readVisibleSnapshotFallback } = await import('@/lib/research/snapshot-fallback');
    const fetcher = vi.fn().mockResolvedValue(new Response('{"company":{"ticker":"AAA"},"valuation_summary":{}}'));
    vi.stubGlobal('fetch', fetcher);
    await expect(readVisibleSnapshotFallback('AAA', new AbortController().signal, 2500)).resolves.toBeNull();
    expect(fetcher).toHaveBeenCalledOnce();
});

it.each([503, 429])('batch pressure %s disables individual reads and keeps Retry-After in the result', async (status) => {
    const tickers = ['AAA', 'BBB', 'CCC'];
    const fetcher = vi.fn().mockResolvedValue(new Response('{"detail":"Busy"}', { status, headers: { 'Retry-After': '1' } }));
    vi.stubGlobal('fetch', fetcher);
    const initial = await readSnapshotBatches(tickers, 50, fetchInBatches, getResearchCompanySnapshots, (ticker) => ticker);
    const single = vi.fn(async () => null);
    const result = await recoverVisibleSnapshots(initial, tickers, single);
    expect(result.pressure).toEqual({ status, retryAfter: '1', retryAfterSeconds: 60 });
    expect([...result.unreadable]).toEqual(tickers);
    expect(fetcher).toHaveBeenCalledOnce();
    expect(single).not.toHaveBeenCalled();
});

it('a 503 without a Retry-After is isolated but is not treated as an admission signal', async () => {
    const tickers = ['AAA'];
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"Unavailable"}', { status: 503 })));
    const initial = await readSnapshotBatches(tickers, 50, fetchInBatches, getResearchCompanySnapshots, (ticker) => ticker);
    const single = vi.fn(async () => null);
    const result = await recoverVisibleSnapshots(initial, tickers, single);
    expect(result.pressure).toBeNull();
    expect([...result.unreadable]).toEqual(tickers);
    expect(single).toHaveBeenCalledOnce();
});
