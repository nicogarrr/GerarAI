import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';

// UNA GET compartida por los tres consumidores del panel de canales:
// dedup de la petición EN VUELO, sin caché una vez resuelta, y un fallo
// no envenena la siguiente llamada.

const DATA = {
    telegramSubs: [],
    emailStatus: null,
    pushStatus: null,
};

function mockFetchOnce(impl: () => Promise<unknown> | unknown) {
    return vi.fn(async () => {
        const body = await impl();
        return body as Response;
    });
}

function okResponse(data: unknown = DATA) {
    return { ok: true, json: async () => ({ data }) } as unknown as Response;
}

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('fetchDeliveryChannels', () => {
    it('tres consumidores a la vez comparten UNA sola GET en vuelo', async () => {
        const spy = mockFetchOnce(() => okResponse());
        vi.stubGlobal('fetch', spy);
        const [a, b, c] = await Promise.all([
            fetchDeliveryChannels(),
            fetchDeliveryChannels(),
            fetchDeliveryChannels(),
        ]);
        expect(spy).toHaveBeenCalledTimes(1);
        expect(spy).toHaveBeenCalledWith('/api/alerts/delivery-channels', { cache: 'no-store', signal: expect.any(AbortSignal) });
        expect(a).toEqual(DATA);
        expect(b).toBe(a); // misma promesa compartida, mismo objeto
        expect(c).toBe(a);
    });

    it('una vez resuelta NO hay caché: la siguiente llamada pide datos frescos', async () => {
        const spy = mockFetchOnce(() => okResponse());
        vi.stubGlobal('fetch', spy);
        await fetchDeliveryChannels();
        await fetchDeliveryChannels();
        expect(spy).toHaveBeenCalledTimes(2);
    });

    it('una comprobación antes de escribir no reutiliza una lectura anterior aún en vuelo', async () => {
        let finish!: (value: Response) => void;
        const older = new Promise<Response>(resolve => { finish = resolve; });
        const fresh = { ...DATA, telegramConfigured: false };
        const spy = vi.fn().mockReturnValueOnce(older).mockResolvedValueOnce(okResponse(fresh));
        vi.stubGlobal('fetch', spy);
        const first = fetchDeliveryChannels();
        const check = fetchDeliveryChannels({ fresh: true });
        finish(okResponse(DATA));
        await expect(first).resolves.toEqual(DATA);
        await expect(check).resolves.toEqual(fresh);
        expect(spy).toHaveBeenCalledTimes(2);
    });

    it('un error HTTP lanza y NO envenena: la siguiente llamada reintenta', async () => {
        const spy = vi
            .fn()
            .mockResolvedValueOnce({ ok: false, status: 500 })
            .mockResolvedValueOnce(okResponse());
        vi.stubGlobal('fetch', spy);
        await expect(fetchDeliveryChannels()).rejects.toThrow('http 500');
        await expect(fetchDeliveryChannels()).resolves.toEqual(DATA);
        expect(spy).toHaveBeenCalledTimes(2);
    });

    it('un cuerpo con error de sección lanza (aunque el HTTP fuera 200)', async () => {
        vi.stubGlobal('fetch', mockFetchOnce(() => ({
            ok: true,
            json: async () => ({ data: null, error: 'sección rota' }),
        })));
        await expect(fetchDeliveryChannels()).rejects.toThrow('sección rota');
    });

    it('un 200 sin data ni error lanza igualmente (respuesta malformada)', async () => {
        vi.stubGlobal('fetch', mockFetchOnce(() => ({
            ok: true,
            json: async () => ({}),
        })));
        await expect(fetchDeliveryChannels()).rejects.toThrow('data missing');
    });
});
