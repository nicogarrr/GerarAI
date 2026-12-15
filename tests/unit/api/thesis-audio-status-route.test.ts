import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchMock = vi.fn();
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: async () => ({ 'x-research-user': 'fixture' }) }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));

beforeEach(() => {
    vi.resetModules();
    vi.stubEnv('FMP_BACKEND_URL', 'https://backend.example');
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

async function read() {
    const { GET } = await import('@/app/api/thesis/[ticker]/audio/status/route');
    const response = await GET(new NextRequest('http://localhost/api/thesis/BN/audio/status?version=2'), {
        params: Promise.resolve({ ticker: 'BN' }),
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('https://backend.example/api/thesis/BN/audio/status?version=2');
    expect(fetchMock.mock.calls[0][1].method).toBeUndefined();
    return response;
}

describe('Thesis audio status relay', () => {
    it.each([
        ['ready', 'fixture-key', { state: 'ready', hasKey: true }],
        ['error', 'fixture-key', { state: 'error', hasKey: true }],
        ['missing', null, { state: 'missing', hasKey: false }],
        ['unavailable', 'fixture-key', { state: 'unavailable' }],
        ['missing', undefined, { state: 'unavailable' }],
        ['error', '', { state: 'unavailable' }],
    ] as const)('relays %s with key %s only when confirmed', async (state, key, expected) => {
        fetchMock.mockResolvedValueOnce(Response.json({ state, key }));
        const response = await read();
        expect(response.status).toBe(200);
        expect(await response.json()).toEqual(expected);
    });

    it.each(['http', 'timeout', 'malformed'] as const)('does not call a synthesis failed after %s', async (fault) => {
        if (fault === 'timeout') fetchMock.mockRejectedValueOnce(new Error('fixture timeout'));
        else if (fault === 'http') fetchMock.mockResolvedValueOnce(Response.json({ state: 'error', key: 'fixture' }, { status: 503 }));
        else fetchMock.mockResolvedValueOnce(new Response('fixture not JSON'));
        const response = await read();
        expect(response.status).toBe(502);
        expect(await response.json()).toEqual({ state: 'unavailable' });
    });
});
