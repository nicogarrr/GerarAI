import { afterEach, expect, it, vi } from 'vitest';

import { GET } from '@/app/api/v1/[...path]/route';

afterEach(() => vi.unstubAllGlobals());

it('relays the raw OpenAPI query and document without authentication or wrapping', async () => {
    const document = { openapi: '3.1.0', info: { title: 'Synthetic API', version: '1' }, paths: {} };
    const fetcher = vi.fn(async (url: string, init: RequestInit) => {
        expect(new URL(url).pathname).toBe('/api/v1/openapi.json');
        expect(new URL(url).search).toBe('?format=raw');
        expect(new Headers(init.headers).has('authorization')).toBe(false);
        return new Response(JSON.stringify(document), { headers: {
            'Content-Type': 'application/json', 'X-Request-Id': 'fixture-id', 'X-RateLimit-Remaining': '59',
        } });
    });
    vi.stubGlobal('fetch', fetcher);
    const response = await GET(new Request('https://fixture.invalid/api/v1/openapi.json?format=raw'), {
        params: Promise.resolve({ path: ['openapi.json'] }),
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(document);
    expect(response.headers.get('x-request-id')).toBe('fixture-id');
    expect(response.headers.get('x-ratelimit-remaining')).toBe('59');
    expect(response.headers.get('cache-control')).toBe('no-store');
});

it.each(['.', '..'])('rejects the non-canonical segment %s without forwarding', async (segment) => {
    const fetcher = vi.fn(async () => new Response(null, { status: 200 }));
    vi.stubGlobal('fetch', fetcher);
    const response = await GET(new Request('https://fixture.invalid/api/v1/fixture'), {
        params: Promise.resolve({ path: [segment] }),
    });
    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe('invalid_path');
    expect(response.headers.get('cache-control')).toBe('no-store');
    expect(fetcher).not.toHaveBeenCalled();
});
