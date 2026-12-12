import { describe, expect, it, vi } from 'vitest';

// getPublicThesis real (#6282): el token va validado por formato antes de
// llamar al backend (un token raro no sale del servidor) y cualquier fallo es
// null: la página decide el 404.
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

    it('backend caído o no-ok: null, la página decide el 404', async () => {
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockRejectedValueOnce(new Error('red'))
            .mockResolvedValueOnce(new Response('x', { status: 500 }));
        await expect(getPublicThesis(TOKEN)).resolves.toBeNull();
        await expect(getPublicThesis(TOKEN)).resolves.toBeNull();
        fetchSpy.mockRestore();
    });

    it('cache: \'no-store\' siempre: un enlace revocado deja de servirse al instante', async () => {
        const payload = { company: { name: 'X', ticker: 'X', currency: null } };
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
        const payload = { company: { name: 'X', ticker: 'X', currency: null } };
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
        const payload = { company: { name: 'X', ticker: 'X', currency: null } };
        const fetchSpy = vi.spyOn(globalThis, 'fetch')
            .mockResolvedValueOnce(new Response(JSON.stringify(payload), { status: 200 }));
        await expect(getPublicThesis(TOKEN)).resolves.toEqual(payload);
        expect(String(fetchSpy.mock.calls[0][0])).toContain(`/api/thesis/share/${TOKEN}`);
        fetchSpy.mockRestore();
    });
});
