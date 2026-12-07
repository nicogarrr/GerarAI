import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handler GET de la lectura de montaje del panel de Telegram en
// /settings: estado del canal + suscripciones en UNA respuesta. Eran dos
// server actions de cliente EN SERIE (medido en prod, 7-dic-2026: 2 POSTs
// seguidos de ~0,4 s cada uno — el segundo arrancaba justo al acabar el
// primero). Mismo contrato que app/api/home/*: 401 antes de leer,
// {data, error} con clave genérica, no-store y Server-Timing. Un fallo de
// las suscripciones degrada a null (como el catch(() => null) anterior);
// un fallo del estado tumba la sección (como el Promise.all anterior).

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getTelegramStatus: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: h.getTelegramStatus,
    getTelegramSubscriptions: h.getTelegramSubscriptions,
}));

import { GET as telegramGET } from '@/app/api/settings/telegram/route';
import { AuthenticationError } from '@/lib/types/errors';

const status = {
    enabled: true,
    has_bot_token: true,
    has_chat_id: true,
    configured: true,
    bot_username: 'GerarAI_bot',
};
const subs = [{ event_type: 'price_alert', enabled: true, chat_id: '123456' }];

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
    h.getTelegramStatus.mockResolvedValue(status);
    h.getTelegramSubscriptions.mockResolvedValue(subs);
});

describe('GET /api/settings/telegram', () => {
    it('sin sesión responde 401 y no llama al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await telegramGET();
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getTelegramStatus).not.toHaveBeenCalled();
        expect(h.getTelegramSubscriptions).not.toHaveBeenCalled();
    });

    it('devuelve estado y suscripciones en una sola respuesta', async () => {
        const res = await telegramGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ data: { status, subscriptions: subs }, error: null });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
    });

    it('las dos lecturas arrancan a la vez (Promise.all, no en serie)', async () => {
        const order: string[] = [];
        h.getTelegramStatus.mockImplementation(() => {
            order.push('status-start');
            return new Promise((resolve) => setTimeout(() => resolve(status), 20));
        });
        h.getTelegramSubscriptions.mockImplementation(() => {
            order.push('subs-start');
            return Promise.resolve(subs);
        });
        await telegramGET();
        expect(order).toEqual(['status-start', 'subs-start']);
    });

    it('suscripciones caídas degradan a null sin tumbar el estado', async () => {
        h.getTelegramSubscriptions.mockRejectedValue(new Error('backend 502'));
        const res = await telegramGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ data: { status, subscriptions: null }, error: null });
    });

    it('estado caído: sección degradada con clave genérica, nunca el error crudo', async () => {
        h.getTelegramStatus.mockRejectedValue(new Error('alerts 502 upstream'));
        const res = await telegramGET();
        const body = await res.json();
        expect(body.data).toEqual({ status: null, subscriptions: null });
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('alerts');
    });
});
