import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { requireAuthenticatedUser } = vi.hoisted(() => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));

import { getFreeIndicators } from '@/lib/actions/free-sources.actions';

const request = vi.fn<(url: string) => Promise<Response>>();

beforeEach(() => {
    requireAuthenticatedUser.mockReset().mockResolvedValue({ id: 'test-user' });
    request.mockReset();
    vi.stubGlobal('fetch', request);
    vi.stubEnv('FREE_SOURCES_ENABLED', '1');
});

afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
});

describe('getFreeIndicators', () => {
    it('requires authentication before any provider request', async () => {
        requireAuthenticatedUser.mockRejectedValue(new Error('Unauthorized'));
        await expect(getFreeIndicators('medio')).rejects.toThrow('Unauthorized');
        expect(request).not.toHaveBeenCalled();
    });

    it('does not call providers with the flag off', async () => {
        vi.stubEnv('FREE_SOURCES_ENABLED', undefined);
        await expect(getFreeIndicators('medio')).resolves.toEqual({ enabled: false, indicators: [] });
        expect(request).not.toHaveBeenCalled();
    });

    it('does not call providers when no wired source covers intraday', async () => {
        await expect(getFreeIndicators('intradia')).resolves.toEqual({ enabled: true, indicators: [] });
        expect(request).not.toHaveBeenCalled();
    });

    it('only calls Frankfurter for the short horizon', async () => {
        request.mockResolvedValue(Response.json({ date: '2026-12-11', rate: 1.16 }));
        const result = await getFreeIndicators('corto');
        expect(result.indicators.map(({ id }) => id)).toEqual(['ecb-eurusd']);
        expect(request).toHaveBeenCalledTimes(1);
        expect(request.mock.calls[0][0]).toMatch(/^https:\/\/api\.frankfurter\.dev\//);
    });

    it('keeps the default medium horizon and isolates provider failures', async () => {
        request.mockImplementation(async (url) => {
            if (url.includes('/debt_to_penny')) throw new Error('Network unavailable');
            if (url.includes('/avg_interest_rates')) return new Response(null, { status: 429 });
            return Response.json({ date: '2026-12-11', rate: 1.16 });
        });
        const result = await getFreeIndicators('invalid');
        expect(result.indicators.map(({ id }) => id)).toEqual(['ecb-eurusd']);
        expect(request).toHaveBeenCalledTimes(3);
    });
});
