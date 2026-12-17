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
        expect(second.c).toEqual([10, 11]);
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
