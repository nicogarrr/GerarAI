import { describe, expect, it, vi } from 'vitest';

// getPublicThesis real (#6282): el token va validado por formato antes de
// llamar al backend; solo la ausencia confirmada debe dar lugar a un 404.
import { getPublicSharedList } from '@/lib/research/public-shared-list';
import { getPublicThesis } from '@/lib/research/public-thesis';

const TOKEN = 'gts_' + 'a'.repeat(24);

describe('getPublicThesis', () => {
    it('token con formato inválido: null sin llamar al backend', async () => {
        const fetchSpy = vi.spyOn(globalThis, 'fetch');
        await expect(getPublicThesis('no-es-un-token')).resolves.toBeNull();
        await expect(getPublicThesis('gts_corto')).resolves.toBeNull();
        expect(fetchSpy).not.toHaveBeenCalled();
        fetchSpy.mockRestore();
    });

    it('backend caído o 500: no confunde el error con una revocación', async () => {
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockRejectedValueOnce(new Error('red'))
            .mockResolvedValueOnce(new Response('x', { status: 500 }));
        await expect(getPublicThesis(TOKEN)).resolves.toBe('offline');
        await expect(getPublicThesis(TOKEN)).resolves.toBe('offline');
        fetchSpy.mockRestore();
    });

    it('cache: \'no-store\' siempre: un enlace revocado deja de servirse al instante', async () => {
        const payload = { company: { name: 'X', ticker: 'X', currency: null }, rating: 'hold' };
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockImplementation(() =>
                Promise.resolve(new Response(JSON.stringify(payload), { status: 200 })));
        await expect(getPublicThesis(TOKEN)).resolves.toEqual(payload);
        await expect(getPublicThesis(TOKEN)).resolves.toEqual(payload);
        for (const call of fetchSpy.mock.calls) {
            expect(call[1]).toMatchObject({ cache: 'no-store' });
        }
        fetchSpy.mockRestore();
    });

    it('reenvia la IP real (X-Forwarded-For) para el limite por IP del backend', async () => {
        const payload = { company: { name: 'X', ticker: 'X', currency: null }, rating: 'hold' };
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockImplementation(() => Promise.resolve(new Response(JSON.stringify(payload), { status: 200 })));
        await getPublicThesis(TOKEN, '203.0.113.7');
        expect(fetchSpy.mock.calls[0][1]).toMatchObject({
            headers: { 'X-Forwarded-For': '203.0.113.7' },
        });
        await getPublicThesis(TOKEN);
        expect(fetchSpy.mock.calls[1][1]).not.toHaveProperty('headers');
        fetchSpy.mockRestore();
    });

    it('backend responde: devuelve la tesis tal cual', async () => {
        const payload = { company: { name: 'X', ticker: 'X', currency: null }, rating: 'hold' };
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockResolvedValueOnce(new Response(JSON.stringify(payload), { status: 200 }));
        await expect(getPublicThesis(TOKEN)).resolves.toEqual(payload);
        expect(String(fetchSpy.mock.calls[0][0])).toContain(`/api/thesis/share/${TOKEN}`);
        fetchSpy.mockRestore();
    });
});

const LIST = 'gls_' + 'b'.repeat(24);

describe.each([
    { kind: 'tesis', read: getPublicThesis, token: TOKEN, wrong: LIST },
    { kind: 'lista', read: getPublicSharedList, token: LIST, wrong: TOKEN },
])('publicación por token: $kind', ({ read, token, wrong }) => {
    it('un prefijo incorrecto o token mal formado no genera tráfico', async () => {
        const spy = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('unexpected'));
        for (const invalid of [wrong, token + '/', token + '?next=x', token + 'x'.repeat(81)]) {
            expect(await read(invalid)).toBeNull();
        }
        expect(spy).not.toHaveBeenCalled();
    });

    it.each([401, 403, 404, 410])('HTTP %i no publica el recurso', async (status) => {
        vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('not public', { status }));
        expect(await read(token)).toBeNull();
    });

    it('429, 503, JSON roto y falta de campos no se convierten en 404', async () => {
        vi.spyOn(globalThis, 'fetch')
            .mockResolvedValueOnce(new Response('slow down', { status: 429 }))
            .mockResolvedValueOnce(new Response('temporary', { status: 503 }))
            .mockResolvedValueOnce(new Response('<html>'))
            .mockResolvedValueOnce(new Response('{}'));
        expect(await read(token)).toEqual({ kind: 'limited', retryAfterSeconds: null });
        expect(await read(token)).toBe('offline');
        expect(await read(token)).toBe('offline');
        expect(await read(token)).toBe('offline');
    });

    it('429 conserva Retry-After para que ambas páginas puedan respetar la espera', async () => {
        vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('slow down', {
            status: 429,
            headers: { 'Retry-After': '30' },
        }));
        expect(await read(token)).toEqual({ kind: 'limited', retryAfterSeconds: 30 });
    });
});

it('una lista revocada tras una visita no reutiliza la copia anterior', async () => {
    const list = { title: 'Modelo', items: [{ symbol: 'MSFT' }] };
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
        .mockResolvedValueOnce(Response.json(list))
        .mockResolvedValueOnce(new Response(null, { status: 404 }));
    expect(await getPublicSharedList(LIST, '203.0.113.7')).toEqual(list);
    expect(await getPublicSharedList(LIST, '203.0.113.7')).toBeNull();
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    for (const [url, options] of fetchSpy.mock.calls) {
        expect(String(url)).toContain('/api/community/lists/by-token/' + LIST);
        expect(options).toMatchObject({ cache: 'no-store', headers: { 'X-Forwarded-For': '203.0.113.7' } });
    }
});

it('un 200 marcado como revocado tampoco expone la lista', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
        Response.json({ title: 'No mostrar', items: [{ symbol: 'MSFT' }], revoked: true }),
    );
    expect(await getPublicSharedList(LIST)).toBeNull();
});
