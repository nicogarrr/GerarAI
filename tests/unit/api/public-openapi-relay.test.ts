import { NextRequest } from 'next/server';
import { afterEach, expect, it, vi } from 'vitest';

import { GET, POST } from '@/app/api/v1/[...path]/route';
import { GET as ROOT_GET } from '@/app/api/v1/route';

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

it('identifies each local outage without exposing implementation details', async () => {
    const fetcher = vi.fn().mockRejectedValue(new Error('synthetic engine detail'));
    vi.stubGlobal('fetch', fetcher);
    const ids = new Set<string>();
    for (let attempt = 0; attempt < 2; attempt++) {
        const response = await GET(new Request('https://fixture.invalid/api/v1/companies'), {
            params: Promise.resolve({ path: ['companies'] }),
        });
        expect(response.status).toBe(502);
        const { error } = await response.json();
        expect(error.code).toBe('engine_unavailable');
        expect(error.message).not.toContain('synthetic engine detail');
        expect(error.request_id).toMatch(/^[a-f0-9]{16}$/);
        expect(response.headers.get('x-request-id')).toBe(error.request_id);
        expect(response.headers.get('cache-control')).toBe('no-store');
        expect(response.headers.has('x-ratelimit-remaining')).toBe(false);
        ids.add(error.request_id);
    }
    expect(ids.size).toBe(2);
    expect(fetcher).toHaveBeenCalledTimes(2);
});

it('also identifies a local method error without losing Allow', async () => {
    const response = POST(new Request('https://fixture.invalid/api/v1/companies', { method: 'POST' }));
    const { error } = await response.json();
    expect(response.status).toBe(405);
    expect(response.headers.get('allow')).toBe('GET, HEAD');
    expect(response.headers.get('cache-control')).toBe('no-store');
    expect(error.code).toBe('method_not_allowed');
    expect(error.request_id).toMatch(/^[a-f0-9]{16}$/);
    expect(response.headers.get('x-request-id')).toBe(error.request_id);
});

it.each([
    [401, 'unauthorized'],
    [429, 'rate_limited'],
    [503, 'engine_unavailable'],
] as const)('preserves the engine error %i, its ID and measured limits', async (status, code) => {
    const body = JSON.stringify({ error: { code, message: 'Fixture', request_id: 'engine-id' } });
    const headers: Record<string, string> = {
        'X-Request-Id': 'engine-id',
        'X-RateLimit-Limit': '60',
        'X-RateLimit-Remaining': status === 429 ? '0' : '41',
        'X-RateLimit-Reset': '1900000000',
    };
    if (status === 401) headers['WWW-Authenticate'] = 'Bearer';
    else headers['Retry-After'] = '12';
    const fetcher = vi.fn(async () => new Response(body, { status, headers }));
    vi.stubGlobal('fetch', fetcher);

    const response = await GET(new Request('https://fixture.invalid/api/v1/companies'), {
        params: Promise.resolve({ path: ['companies'] }),
    });
    expect(response.status).toBe(status);
    expect(await response.text()).toBe(body);
    expect(response.headers.get('cache-control')).toBe('no-store');
    for (const [name, value] of Object.entries(headers)) {
        expect(response.headers.get(name)).toBe(value);
    }
    expect(fetcher).toHaveBeenCalledTimes(1);
});

it.each([
    ['en-US', 'Public API v1 is read-only. Use GET.', 'The API path is invalid.', 'The data engine is not responding. Try again in a few seconds.'],
    ['es', 'La API pública v1 es de solo lectura: usa GET.', 'La ruta de la API no es válida.', 'El motor de datos no responde. Reinténtalo en unos segundos.'],
    ['xx', 'La API pública v1 es de solo lectura: usa GET.', 'La ruta de la API no es válida.', 'El motor de datos no responde. Reinténtalo en unos segundos.'],
])('local errors use the selected language without forwarding it (%s)', async (locale, method, path, unavailable) => {
    const fetcher = vi.fn(async (_url: string, _init: RequestInit) => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetcher);
    const request = (verb: string) => new NextRequest('https://fixture.invalid/api/v1/companies', {
        method: verb, headers: { cookie: `gerarai_locale=${locale}`, 'accept-language': 'en' },
    });
    const readOnly = POST(request('POST'));
    const invalid = await GET(request('GET'), { params: Promise.resolve({ path: ['.'] }) });
    const offline = await GET(request('GET'), { params: Promise.resolve({ path: ['companies'] }) });
    expect((await readOnly.json()).error.message).toBe(method);
    expect((await invalid.json()).error.message).toBe(path);
    expect((await offline.json()).error.message).toBe(unavailable);
    expect(fetcher).toHaveBeenCalledOnce();
    const headers = new Headers(fetcher.mock.calls[0][1].headers);
    expect(headers.has('cookie')).toBe(false);
    expect(headers.has('accept-language')).toBe(false);
});

it('la raíz /api/v1 responde el error estándar, no el genérico de /api', async () => {
    const response = ROOT_GET();
    expect(response.status).toBe(404);
    const { error } = await response.json();
    expect(error.code).toBe('not_found');
    expect(error.message).toBe('Ruta de API no encontrada. La documentación está en /developers.');
    expect(error.request_id).toMatch(/^[a-f0-9]{16}$/);
    expect(response.headers.get('x-request-id')).toBe(error.request_id);
    expect(response.headers.get('allow')).toBe('GET, HEAD');
});
