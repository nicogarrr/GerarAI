import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { requireAuthenticatedUser, fetchJSON, researchIdentityHeaders } = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    fetchJSON: vi.fn(),
    researchIdentityHeaders: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/upstream/finnhub', () => ({ fetchJSON }));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders }));

const loadModule = async (apiKey?: string) => {
    vi.resetModules();
    if (apiKey === undefined) delete process.env.FINNHUB_API_KEY;
    else process.env.FINNHUB_API_KEY = apiKey;
    return import('@/lib/actions/finnhub.actions');
};

beforeEach(() => {
    vi.clearAllMocks();
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
    researchIdentityHeaders.mockResolvedValue({});
    process.env.FMP_BACKEND_URL = 'https://backend.internal';
});

afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env.FINNHUB_API_KEY;
    delete process.env.FMP_BACKEND_URL;
});

const okPayload = { s: 'ok', c: [10, 11], t: [1_730_000_000, 1_731_000_000], o: [9, 10], h: [12, 13], l: [8, 9], v: [100, 200] };

const okResponse = () => ({ ok: true, json: async () => okPayload });
const failResponse = () => ({ ok: false, json: async () => ({}) });

describe('getCandles: un abort de 8 s no deja la ficha sin velas (5-nov-2026)', () => {
    it('reintenta una vez con más margen si el primer intento al backend aborta', async () => {
        const { getCandles } = await loadModule(undefined);
        const fetchMock = vi.fn()
            .mockRejectedValueOnce(new DOMException('The operation timed out', 'TimeoutError'))
            .mockResolvedValueOnce(okResponse());
        vi.stubGlobal('fetch', fetchMock);
        const result = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(result.s).toBe('ok');
        expect(result.c).toEqual([10, 11]);
    });

    it('sirve el último dato bueno si Finnhub y los dos intentos al backend fallan', async () => {
        const { getCandles } = await loadModule(undefined);
        const fetchMock = vi.fn().mockResolvedValue(okResponse());
        vi.stubGlobal('fetch', fetchMock);
        const first = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(first.s).toBe('ok');
        expect(fetchMock).toHaveBeenCalledTimes(1);

        // Pasada la frescura (15 min) pero dentro del stale (6 h): reintenta
        // contra el backend y, si cae, sirve el último dato bueno.
        const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 16 * 60_000);
        try {
            fetchMock.mockReset().mockRejectedValue(new Error('backend caído'));
            const second = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
            expect(fetchMock).toHaveBeenCalledTimes(2); // intento + reintento
            expect(second.s).toBe('ok');
            expect(second.c).toEqual([10, 11]);
        } finally {
            nowSpy.mockRestore();
        }
    });

    it('en fresco sirve la caché sin repetir la cadena (snapshot y gráfico comparten velas)', async () => {
        const { getCandles } = await loadModule(undefined);
        const fetchMock = vi.fn().mockResolvedValue(okResponse());
        vi.stubGlobal('fetch', fetchMock);
        const first = await getCandles('ASTS', 1_730_000_000, 1_762_000_000, 'D', 900);
        expect(first.c).toEqual([10, 11]);
        // Segunda petición segundos después (el gráfico tras el snapshot),
        // con la ventana exacta ligeramente distinta: ni un fetch más, y
        // solo las velas dentro de su ventana.
        const second = await getCandles('ASTS', 1_730_000_030, 1_762_000_060, 'D', 900);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(second.c).toEqual([11]);
        expect(second.t).toEqual([1_731_000_000]);
    });

    it('peticiones concurrentes de la misma ventana comparten un solo fetch', async () => {
        const { getCandles } = await loadModule(undefined);
        let finish!: (value: unknown) => void;
        const fetchMock = vi.fn().mockReturnValue(new Promise((resolve) => { finish = resolve; }));
        vi.stubGlobal('fetch', fetchMock);
        const both = Promise.all([
            getCandles('ASTS', 1_730_000_000, 1_762_000_000, 'D', 900),
            getCandles('ASTS', 1_730_000_030, 1_762_000_060, 'D', 900),
        ]);
        // Deja que ambas entren en getCandles antes de resolver el backend.
        await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        finish(okResponse());
        const [first, second] = await both;
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(first.c).toEqual([10, 11]);
        expect(second.c).toEqual([11]);
        expect(second.t).toEqual([1_731_000_000]);
    });

    it('un 403 de Finnhub se recuerda por símbolo y no se repaga en otro rango', async () => {
        const { getCandles } = await loadModule('key');
        fetchJSON.mockRejectedValue(new Error('Failed to fetch https://finnhub.example/stock/candle: 403 Forbidden'));
        const fetchMock = vi.fn().mockResolvedValue(okResponse());
        vi.stubGlobal('fetch', fetchMock);
        const first = await getCandles('ASTS', 1_730_000_000, 1_762_000_000);
        expect(first.source).toBe('Yahoo Finance');
        expect(fetchJSON).toHaveBeenCalledTimes(1);
        // Otro rango (otra clave de caché): directo al backend, sin Finnhub.
        const second = await getCandles('ASTS', 1_730_000_000 - 10 * 86_400, 1_762_000_000);
        expect(second.source).toBe('Yahoo Finance');
        expect(fetchJSON).toHaveBeenCalledTimes(1);
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('sin dato bueno previo y con todo caído devuelve no_data (estado honesto)', async () => {
        const { getCandles } = await loadModule(undefined);
        const fetchMock = vi.fn().mockResolvedValue(failResponse());
        vi.stubGlobal('fetch', fetchMock);
        const result = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(result.s).toBe('no_data');
        expect(result.c).toEqual([]);
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it.each([503, 429])('no reintenta en caliente al recibir %s con Retry-After', async (status) => {
        const { getCandles } = await loadModule(undefined);
        const clock = vi.spyOn(Date, 'now').mockReturnValue(1_762_000_000_000);
        try {
            const request = vi.fn().mockImplementation(() => new Response(null, {
                status, headers: { 'Retry-After': '37' },
            }));
            vi.stubGlobal('fetch', request);
            const result = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
            expect(result).toMatchObject({ s: 'no_data', c: [], retryAt: 1_762_000_037_000 });
            clock.mockReturnValue(1_762_000_005_000);
            await expect(getCandles('CHTR', 1_730_000_030, 1_762_000_060)).resolves.toMatchObject({ retryAt: 1_762_000_037_000 });
            await expect(getCandles('CHTR', 1_761_000_000, 1_762_000_060, '60')).resolves.toMatchObject({ retryAt: 1_762_000_037_000 });
            expect(request).toHaveBeenCalledTimes(1);
            clock.mockReturnValue(1_762_000_037_000);
            request.mockResolvedValueOnce(okResponse());
            const recovered = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
            expect(recovered).toMatchObject({s: 'ok', c: [10, 11]});
            expect(recovered).not.toHaveProperty('retryAt');
            expect(request).toHaveBeenCalledTimes(2);
        } finally {
            clock.mockRestore();
        }
    });

    it('conserva una fecha HTTP de la pausa y la última serie buena no pierde su fuente', async () => {
        const { getCandles } = await loadModule(undefined);
        const now = 1_762_000_000_000;
        const clock = vi.spyOn(Date, 'now').mockReturnValue(now);
        try {
            const request = vi.fn().mockResolvedValueOnce(okResponse());
            vi.stubGlobal('fetch', request);
            await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
            clock.mockReturnValue(now + 16 * 60_000);
            const retryAt = now + 16 * 60_000 + 15_000;
            request.mockImplementation(() => Promise.resolve(new Response(null, {
                status: 503, headers: { 'Retry-After': new Date(retryAt).toUTCString() },
            })));
            await expect(getCandles('TEST', 1_730_000_000, 1_762_000_000)).resolves.toMatchObject({ s: 'no_data', retryAt });
            await expect(getCandles('CHTR', 1_730_000_000, 1_762_000_000)).resolves.toMatchObject({ s: 'ok', c: [10, 11], source: 'Yahoo Finance', retryAt });
            await expect(getCandles('CHTR', 1_730_000_030, 1_762_000_000)).resolves.toMatchObject({ c: [11], source: 'Yahoo Finance', retryAt });
            expect(request).toHaveBeenCalledTimes(3); // semilla, presión sin copia, presión con copia
        } finally {
            clock.mockRestore();
        }
    });

    it.each([[5, 30], [30, 5]])('rangos D/60 ya en vuelo: conserva el mayor plazo de %s y %s s', async (firstSeconds, secondSeconds) => {
        const { getCandles } = await loadModule(undefined);
        const start = 1_762_000_000_000;
        const clock = vi.spyOn(Date, 'now').mockReturnValue(start);
        const responses = new Map<string, (response: Response) => void>();
        try {
            const request = vi.fn((url: string) => new Promise<Response>((resolve) => {
                responses.set(new URL(url).searchParams.get('resolution')!, resolve);
            }));
            vi.stubGlobal('fetch', request);
            const daily = getCandles('CHTR', 1_730_000_000, 1_762_000_000, 'D');
            const hourly = getCandles('CHTR', 1_761_000_000, 1_762_000_000, '60');
            await vi.waitFor(() => expect(responses.size).toBe(2));
            const limit = (seconds: number) => new Response(null, { status: 503, headers: { 'Retry-After': String(seconds) } });
            responses.get('D')!(limit(firstSeconds));
            expect((await daily).retryAt).toBe(start + firstSeconds * 1000);
            responses.get('60')!(limit(secondSeconds));
            const honored = (await hourly).retryAt;
            clock.mockReturnValue(start + 5000);
            // El stub no deja la prueba colgada si hubo un GET prematuro.
            request.mockResolvedValueOnce(new Response(JSON.stringify(okPayload)));
            const followup = await getCandles('CHTR', 1_730_000_000, 1_762_000_000, 'D');
            expect({ honored, retryAt: followup.retryAt, requests: request.mock.calls.length }).toEqual({
                honored: start + 30_000, retryAt: start + 30_000, requests: 2,
            });
        } finally {
            clock.mockRestore();
        }
    });

    it('la pausa de un usuario y listado no bloquea a otro usuario ni otro símbolo', async () => {
        const { getCandles } = await loadModule(undefined);
        const request = vi.fn().mockResolvedValueOnce(new Response(null, { status: 429, headers: { 'Retry-After': '30' } }))
            .mockImplementation(() => okResponse());
        vi.stubGlobal('fetch', request);
        await expect(getCandles('CHTR', 1_730_000_000, 1_762_000_000)).resolves.toHaveProperty('retryAt');
        await expect(getCandles('TEST', 1_730_000_000, 1_762_000_000)).resolves.not.toHaveProperty('retryAt');
        requireAuthenticatedUser.mockResolvedValueOnce({ id: 'tenant-two' });
        await expect(getCandles('CHTR', 1_730_000_000, 1_762_000_000)).resolves.not.toHaveProperty('retryAt');
        expect(request).toHaveBeenCalledTimes(3);
    });

    it('una ventana 404 conocida no se reintenta ni se anuncia como pausa', async () => {
        const { getCandles } = await loadModule(undefined);
        const request = vi.fn().mockImplementation(() => new Response(null, { status: 404 }));
        vi.stubGlobal('fetch', request);
        const result = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(request).toHaveBeenCalledTimes(1);
        expect(result).toMatchObject({ s: 'no_data', c: [], emptyWindow: true });
        expect(result).not.toHaveProperty('retryAt');
    });

    it('un 403 de Finnhub cae al fallback y lo cachea para la siguiente', async () => {
        const { getCandles } = await loadModule('key');
        fetchJSON.mockRejectedValue(new Error('403'));
        const fetchMock = vi.fn().mockResolvedValue(okResponse());
        vi.stubGlobal('fetch', fetchMock);
        const first = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(first.source).toBe('Yahoo Finance');
        fetchMock.mockReset().mockRejectedValue(new Error('caído'));
        fetchJSON.mockRejectedValue(new Error('403'));
        const second = await getCandles('CHTR', 1_730_000_000, 1_762_000_000);
        expect(second.s).toBe('ok');
        expect(second.c).toEqual([10, 11]);
    });
});
