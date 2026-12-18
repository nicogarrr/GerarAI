import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { identity, user } = vi.hoisted(() => ({ identity: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: identity }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));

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
        const fetchMock = vi.fn().mockResolvedValue(new Response('epub fixture', {
            headers: { 'X-Thesis-Export-Selection': 'published' },
        }));
        vi.stubGlobal('fetch', fetchMock);
        const res = await get('?published=1');
        expect(res.status).toBe(200);
        expect(await res.text()).toBe('epub fixture');
        expect(fetchMock.mock.calls[0][0]).toBe('https://backend.example/api/thesis/SAN/epub?published=1');
        expect(identity).toHaveBeenCalledWith({ method: 'GET', path: '/api/thesis/SAN/epub' });
    });

    it('un backend anterior sin recibo no entrega su binario como publicado', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('borrador fixture')));
        const res = await get('?published=1');
        expect(res.status).toBe(502);
        expect(res.headers.get('content-disposition')).toBeNull();
        expect(await res.text()).not.toContain('borrador fixture');
    });

    it('no reintenta en modo sin filtro cuando no hay tesis publicada', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 404 }));
        vi.stubGlobal('fetch', fetchMock);
        expect((await get('?published=true')).status).toBe(404);
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('conserva compatibilidad sin selección explícita', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('epub fixture'));
        vi.stubGlobal('fetch', fetchMock);
        expect((await get()).status).toBe(200);
        expect(fetchMock.mock.calls[0][0]).toBe('https://backend.example/api/thesis/SAN/epub');
    });
});
