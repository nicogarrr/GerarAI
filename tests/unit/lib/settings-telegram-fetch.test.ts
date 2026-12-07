import { beforeEach, describe, expect, it, vi } from 'vitest';

// Fetcher cliente de la lectura de montaje del panel de Telegram migrada de
// dos server actions EN SERIE a un route handler GET: URL exacta, contrato
// {data, error} y degradación por lanzo (el panel pinta el error visible con
// reintento, como cuando la action de estado rechazaba).

import { fetchTelegramPanel } from '@/lib/settings/telegram-panel-fetch';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const jsonResponse = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

const status = {
    enabled: true,
    has_bot_token: true,
    has_chat_id: true,
    configured: true,
    bot_username: 'GerarAI_bot',
};

beforeEach(() => fetchMock.mockReset());

describe('fetchTelegramPanel', () => {
    it('pide GET /api/settings/telegram y devuelve estado y suscripciones', async () => {
        const subs = [{ event_type: 'price_alert', enabled: true, chat_id: '123456' }];
        fetchMock.mockResolvedValue(jsonResponse({ data: { status, subscriptions: subs }, error: null }));
        expect(await fetchTelegramPanel()).toEqual({ status, subscriptions: subs });
        expect(fetchMock.mock.calls[0][0]).toBe('/api/settings/telegram');
    });

    it('suscripciones null pasan tal cual (el panel las omite, como antes)', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: { status, subscriptions: null }, error: null }));
        expect(await fetchTelegramPanel()).toEqual({ status, subscriptions: null });
    });

    it('error de sección, HTTP o estado ausente lanza (error visible con reintento)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: { status: null, subscriptions: null }, error: 'ui.sectionError.network' }));
        await expect(fetchTelegramPanel()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchTelegramPanel()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: { status: null, subscriptions: null }, error: null }));
        await expect(fetchTelegramPanel()).rejects.toThrow();
    });
});
