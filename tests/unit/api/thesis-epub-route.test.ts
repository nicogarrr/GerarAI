import { readFileSync } from 'node:fs';
import { buildXlsx } from '@/lib/export/table-export';
import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { identity, user } = vi.hoisted(() => ({ identity: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: identity }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));

const epub = readFileSync('tests/unit/api/fixtures/thesis-example.epub');
const selected = {
    'Content-Type': 'application/epub+zip',
    'X-Thesis-Export-Selection': 'published',
};

async function get(query = '') {
    const { GET } = await import('@/app/api/thesis/[ticker]/epub/route');
    return GET(new NextRequest(`http://localhost/api/thesis/san/epub${query}`), {
        params: Promise.resolve({ ticker: 'san' }),
    });
}

beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    vi.stubEnv('FMP_BACKEND_URL', 'https://backend.example');
    user.mockResolvedValue({ id: 'fixture' });
    identity.mockResolvedValue({});
});
afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
});

describe('descarga EPUB publicada', () => {
    it('reenvía la selección y descarga solo con el recibo de la versión publicada', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(new Uint8Array(epub), { headers: selected }));
        vi.stubGlobal('fetch', fetchMock);
        const res = await get('?published=1');
        expect(res.status).toBe(200);
        expect(new Uint8Array(await res.arrayBuffer())).toEqual(new Uint8Array(epub));
        expect(res.headers.get('content-disposition')).toContain('gerarai-thesis-SAN.epub');
        expect(fetchMock.mock.calls[0][0]).toBe('https://backend.example/api/thesis/SAN/epub?published=1');
        expect(identity).toHaveBeenCalledWith({ method: 'GET', path: '/api/thesis/SAN/epub' });
    });

    it('un backend anterior sin recibo no entrega su binario como publicado', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(new Uint8Array(epub), { headers: { 'Content-Type': 'application/epub+zip' } })));
        const res = await get('?published=1');
        expect(res.status).toBe(502);
        expect(res.headers.get('content-disposition')).toBeNull();
        expect(res.headers.get('content-type')).toContain('application/json');
    });

    it('no reintenta en modo sin filtro cuando no hay tesis publicada', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 404 }));
        vi.stubGlobal('fetch', fetchMock);
        expect((await get('?published=true')).status).toBe(404);
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('conserva compatibilidad sin selección explícita', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(new Uint8Array(epub), { headers: { 'Content-Type': 'application/epub+zip' } }));
        vi.stubGlobal('fetch', fetchMock);
        expect((await get()).status).toBe(200);
        expect(fetchMock.mock.calls[0][0]).toBe('https://backend.example/api/thesis/SAN/epub');
    });
    it.each([
        ['no content', () => new Response(null, { status: 204, headers: selected })],
        ['wrong type', () => new Response(new Uint8Array(epub), { headers: { ...selected, 'Content-Type': 'application/octet-stream' } })],
        ['non-ZIP data', () => new Response('not a book', { headers: selected })],
        ['an ordinary ZIP', () => new Response(new Uint8Array(buildXlsx(['A'], [['B']])), { headers: selected })],
        ['truncated EPUB', () => new Response(new Uint8Array(epub.subarray(0, epub.length - 22)), { headers: selected })],
    ])('does not serve %s as a published EPUB', async (_name, body) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(body()));
        const res = await get('?published=1');
        expect(res.status).toBe(502);
        expect(res.headers.get('content-disposition')).toBeNull();
        expect(res.headers.get('content-type')).toContain('application/json');
    });
});
