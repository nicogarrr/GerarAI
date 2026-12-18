import { beforeEach, describe, expect, it, vi } from 'vitest';

// Fetchers cliente de las lecturas de montaje de /alerts migradas de seis
// server actions EN SERIE a route handlers GET en paralelo: URL exacta,
// contrato {data, error} y degradación por lanzo (cada componente conserva
// su error visible, como cuando la action rechazaba). fetchDeliveryChannels
// comparte la petición en vuelo: los tres consumidores (panel de canales,
// correo y push) montan a la vez y deben hacer UNA sola GET.

import { ALERTS_OVERVIEW_TIMEOUT_MS, fetchAlertsOverview } from '@/lib/alerts/alerts-overview-fetch';
import { fetchAlertInbox } from '@/lib/alerts/alerts-inbox-fetch';
import { ALERTS_ENGINE_TIMEOUT_MS, ALERTS_RATE_RETRY_MS, ALERTS_READ_TIMEOUT_MS } from '@/lib/alerts/inbox';
import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const jsonResponse = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

const overview = {
    result: { ok: true, alerts: [] },
    telegramStatus: null,
    recent: [],
};
const channels = {
    telegramSubs: [{ event_type: 'price_alert', enabled: true, chat_id: '1' }],
    emailStatus: { configured: true, preferences: [] },
    pushStatus: { configured: true, public_key: 'k', preferences: [] },
};

// Con llaves: sin ellas el arrow devuelve el mock y Vitest lo registra
// como cleanup, llamando fetchMock() sin argumentos tras cada test
// (rompía el mock que lee init.signal en el test de los 20 s).
beforeEach(() => { fetchMock.mockReset(); });

describe('fetchAlertsOverview', () => {
    const sample = { ...overview, recent: [{ id: 1 }] };
    const exact = {
        recent: [{ id: 2 }],
        page: {
            total: 34, offset: 0, limit: 15, priorityOnly: true,
            openCount: { open: 33, critical: 0, high: 1, medium: 32, low: 0, info: 0 },
        },
    };

    it('lanza ambas lecturas en paralelo y muestra reglas sin usar la muestra como total', async () => {
        let finish!: (response: Response) => void;
        const delayed = new Promise<Response>((resolve) => { finish = resolve; });
        fetchMock.mockReturnValueOnce(delayed)
            .mockResolvedValueOnce(jsonResponse({ data: sample, error: null }));
        const preview = vi.fn();
        const onInbox = vi.fn();
        const final = fetchAlertsOverview(preview, onInbox);
        expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
            '/api/alerts/inbox?offset=0&priority_only=true',
            '/api/alerts/overview',
        ]);
        // El total tarda: la página no espera a la bandeja para ser usable.
        expect(await final).toEqual({ ...sample, page: null, inboxPending: true });
        expect(preview).toHaveBeenCalledWith(sample);
        expect(onInbox).not.toHaveBeenCalled();
        finish(jsonResponse({ data: exact, error: null }));
        await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith(exact));
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('si termina antes el total, no intercala la muestra', async () => {
        const preview = vi.fn();
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: exact, error: null }))
            .mockImplementationOnce(async () => {
                await new Promise((resolve) => setTimeout(resolve, 10));
                return jsonResponse({ data: sample, error: null });
            });
        expect(await fetchAlertsOverview(preview)).toEqual({ ...overview, ...exact });
        expect(preview).not.toHaveBeenCalled();
    });

    it('si falla el recuento conserva la muestra, nunca inventa un total y no repite lecturas', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 503))
            .mockResolvedValueOnce(jsonResponse({ data: sample, error: null }));
        const onInbox = vi.fn();
        const result = await fetchAlertsOverview(undefined, onInbox);
        if (result.inboxPending) {
            await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith({ inboxError: true }));
        } else {
            expect(result).toEqual({ ...sample, page: null, inboxError: true });
        }
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it.each([
        ['HTTP 200 con resultado degradado', () => jsonResponse({ data: { ...overview, result: { ok: false, cause: 'offline' } }, error: null })],
        ['HTTP 503', () => jsonResponse({}, 503)],
        ['HTTP 200 con error de sección', () => jsonResponse({ data: null, error: 'ui.sectionError.server' })],
        ['timeout', () => new DOMException('Fixture timed out', 'AbortError')],
    ] as const)('conserva el 403 recibido antes de un overview tardío: %s', async (_kind, outcome) => {
        let finish!: (result: Response | Error) => void;
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.session' }, 403))
            .mockReturnValueOnce(new Promise<Response>((resolve, reject) => {
                finish = (result) => { if (result instanceof Error) reject(result); else resolve(result); };
            }));
        const onInbox = vi.fn(() => finish(outcome()));
        await expect(fetchAlertsOverview(undefined, onInbox)).rejects.toThrow('alerts overview http 403');
        expect(onInbox).toHaveBeenCalledExactlyOnceWith({ accessStatus: 403 });
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('el 401 local más reciente del overview no se convierte en 403', async () => {
        let finish!: (response: Response) => void;
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.session' }, 403))
            .mockReturnValueOnce(new Promise<Response>((resolve) => { finish = resolve; }));
        const onInbox = vi.fn(() => finish(jsonResponse({}, 401)));
        await expect(fetchAlertsOverview(undefined, onInbox)).rejects.toThrow('alerts overview http 401');
    });

    it('si se retira el acceso, la lectura de la cuenta tampoco conserva la muestra', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 403))
            .mockResolvedValueOnce(jsonResponse({ data: sample, error: null }));
        const onInbox = vi.fn();
        const result = await fetchAlertsOverview(undefined, onInbox).catch((e: Error) => e);
        if (result instanceof Error) {
            expect(result.message).toBe('alerts overview http 403');
        } else {
            await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith({ accessStatus: 403 }));
        }
    });

    it('el motor anterior puede etiquetar explícitamente una muestra sin totales', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: { recent: sample.recent, page: null }, error: null }))
            .mockResolvedValueOnce(jsonResponse({ data: overview, error: null }));
        const onInbox = vi.fn();
        const result = await fetchAlertsOverview(undefined, onInbox);
        if (result.inboxPending) {
            await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith({ recent: sample.recent, page: null }));
        } else {
            expect(result).toEqual({ ...sample, page: null });
        }
    });

    it('error de sección, HTTP o resultado ausente lanza (error inline con reintento)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 503))
            .mockResolvedValueOnce(jsonResponse({ data: { result: null, telegramStatus: null, recent: [] }, error: 'ui.sectionError.network' }));
        await expect(fetchAlertsOverview()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 503))
            .mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchAlertsOverview()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 503))
            .mockResolvedValueOnce(jsonResponse({ data: { result: null, telegramStatus: null, recent: [] }, error: null }));
        await expect(fetchAlertsOverview()).rejects.toThrow();
    });

    it('la bandeja que llega antes que las reglas se pinta sin esperar al overview', async () => {
        let finishOverview!: (response: Response) => void;
        const delayedOverview = new Promise<Response>((resolve) => { finishOverview = resolve; });
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: exact, error: null }))
            .mockReturnValueOnce(delayedOverview);
        const preview = vi.fn();
        const onInbox = vi.fn();
        const final = fetchAlertsOverview(preview, onInbox);
        // Motor degradado en reglas: la bandeja exacta ya se entrega.
        await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith(exact));
        expect(preview).not.toHaveBeenCalled();
        finishOverview(jsonResponse({ data: sample, error: null }));
        const result = await final;
        expect(result.inboxDelivered).toBe(true);
        expect(result.page).toBeNull();
        expect(onInbox).toHaveBeenCalledTimes(1);
        expect(preview).not.toHaveBeenCalled();
    });
    it('si reglas falla, la bandeja exacta que llega después no se descarta', async () => {
        let finishInbox!: (response: Response) => void;
        const delayedInbox = new Promise<Response>((resolve) => { finishInbox = resolve; });
        fetchMock.mockReturnValueOnce(delayedInbox)
            .mockResolvedValueOnce(jsonResponse({}, 500));
        const onInbox = vi.fn();
        await expect(fetchAlertsOverview(undefined, onInbox)).rejects.toThrow('alerts overview http 500');
        expect(onInbox).not.toHaveBeenCalled();
        finishInbox(jsonResponse({ data: exact, error: null }));
        await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith(exact));
        expect(onInbox).toHaveBeenCalledTimes(1);
    });

    it('resultado !ok con bandeja en vuelo declara inboxPending y entrega al llegar', async () => {
        let finishInbox!: (response: Response) => void;
        const delayedInbox = new Promise<Response>((resolve) => { finishInbox = resolve; });
        fetchMock.mockReturnValueOnce(delayedInbox)
            .mockResolvedValueOnce(jsonResponse({
                data: { result: { ok: false, cause: 'offline' }, telegramStatus: null, recent: [] },
                error: null,
            }));
        const onInbox = vi.fn();
        const result = await fetchAlertsOverview(undefined, onInbox);
        expect(result.inboxPending).toBe(true);
        finishInbox(jsonResponse({ data: exact, error: null }));
        await vi.waitFor(() => expect(onInbox).toHaveBeenCalledWith(exact));
    });
});

describe('fetchDeliveryChannels', () => {
    it('pide GET /api/alerts/delivery-channels y devuelve los datos', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: channels, error: null }));
        expect(await fetchDeliveryChannels()).toEqual(channels);
        expect(fetchMock.mock.calls[0][0]).toBe('/api/alerts/delivery-channels');
    });

    it('tres llamadas a la vez comparten UNA petición en vuelo', async () => {
        fetchMock.mockImplementation(() => new Promise<Response>((resolve) => {
            setTimeout(() => resolve(jsonResponse({ data: channels, error: null })), 50);
        }));
        const [a, b, c] = await Promise.all([
            fetchDeliveryChannels(),
            fetchDeliveryChannels(),
            fetchDeliveryChannels(),
        ]);
        expect(a).toEqual(channels);
        expect(b).toEqual(channels);
        expect(c).toEqual(channels);
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('una vez resuelta, la siguiente llamada pide de nuevo (sin caché tras mutaciones)', async () => {
        fetchMock.mockImplementation(() => Promise.resolve(jsonResponse({ data: channels, error: null })));
        await fetchDeliveryChannels();
        await fetchDeliveryChannels();
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('error de sección o HTTP lanza y no envenena la siguiente llamada', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.network' }));
        await expect(fetchDeliveryChannels()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchDeliveryChannels()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: channels, error: null }));
        expect(await fetchDeliveryChannels()).toEqual(channels);
    });
});

describe('búsqueda de bandeja en servidor', () => {
    it('fetchAlertInbox manda q codificado y sin búsqueda no lo manda', async () => {
        const page = { recent: [], page: { total: 0 } };
        // Cada GET devuelve un cuerpo distinto, consumible una sola vez.
        fetchMock.mockImplementation(async () => jsonResponse({ data: page, error: null }));
        await fetchAlertInbox(0, true, undefined, ' san.mc ');
        expect(fetchMock.mock.calls.at(-1)?.[0])
            .toBe('/api/alerts/inbox?offset=0&priority_only=true&q=san.mc');
        await fetchAlertInbox(15, false);
        expect(fetchMock.mock.calls.at(-1)?.[0])
            .toBe('/api/alerts/inbox?offset=15&priority_only=false');
    });
});

describe('plazo de lectura de la bandeja frente al presupuesto del motor', () => {
    it('el navegador sobrevive al tope servidor→motor (30 s) en bandeja, overview y campana', () => {
        // Regresión retest 2026-12-18: navegador 15 s frente a servidor
        // 30 s abortaba respuestas válidas entre 15 y 30 s; la bandeja
        // quedaba en error/«Calculando el total…», Reconocer/Descartar
        // deshabilitados y la campana con un conteo viejo.
        expect(ALERTS_READ_TIMEOUT_MS).toBeGreaterThan(ALERTS_ENGINE_TIMEOUT_MS);
        expect(ALERTS_OVERVIEW_TIMEOUT_MS).toBe(ALERTS_READ_TIMEOUT_MS);
    });

    it('una bandeja que responde a los 20 s llega, no se aborta a los 15 s', async () => {
        vi.useFakeTimers();
        try {
            const page = { recent: [], page: { total: 0 } };
            fetchMock.mockImplementation((_url: string, init: { signal: AbortSignal }) =>
                new Promise<Response>((resolve, reject) => {
                    const timer = setTimeout(
                        () => resolve(jsonResponse({ data: page, error: null })), 20_000);
                    init.signal.addEventListener('abort', () => {
                        clearTimeout(timer);
                        reject(new DOMException('The operation was aborted', 'AbortError'));
                    });
                }));
            const promise = fetchAlertInbox(0, true);
            await vi.advanceTimersByTimeAsync(20_000);
            await expect(promise).resolves.toEqual(page);
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('429 en la primera carga de /alerts', () => {
    it('el sobre rateLimit de la bandeja se distingue como http 429', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.rateLimit' }));
        await expect(fetchAlertInbox(0, true)).rejects.toThrow('alert inbox http 429');
    });
    it('el reintento automático espera a que salga la ventana de 60 s', () => {
        // Los rechazos cuentan en la ventana: reintentar antes alarga
        // el bloqueo; a los 60 s el badge ya volvía coherente.
        expect(ALERTS_RATE_RETRY_MS).toBeGreaterThan(60_000);
        expect(ALERTS_RATE_RETRY_MS).toBeLessThanOrEqual(65_000);
    });
});
