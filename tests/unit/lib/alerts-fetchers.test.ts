import { beforeEach, describe, expect, it, vi } from 'vitest';

// Fetchers cliente de las lecturas de montaje de /alerts migradas de seis
// server actions EN SERIE a dos route handlers GET en paralelo: URL exacta,
// contrato {data, error} y degradación por lanzo (cada componente conserva
// su error visible, como cuando la action rechazaba). fetchDeliveryChannels
// comparte la petición en vuelo: los tres consumidores (panel de canales,
// correo y push) montan a la vez y deben hacer UNA sola GET.

import { fetchAlertsOverview } from '@/lib/alerts/alerts-overview-fetch';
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

beforeEach(() => fetchMock.mockReset());

describe('fetchAlertsOverview', () => {
    it('pide GET /api/alerts/overview y devuelve los datos', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: overview, error: null }));
        expect(await fetchAlertsOverview()).toEqual(overview);
        expect(fetchMock.mock.calls[0][0]).toBe('/api/alerts/overview');
    });

    it('error de sección, HTTP o resultado ausente lanza (error inline con reintento)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: { result: null, telegramStatus: null, recent: [] }, error: 'ui.sectionError.network' }));
        await expect(fetchAlertsOverview()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchAlertsOverview()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: { result: null, telegramStatus: null, recent: [] }, error: null }));
        await expect(fetchAlertsOverview()).rejects.toThrow();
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
