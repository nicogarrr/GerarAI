import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers GET de las lecturas de montaje de /alerts. Eran SEIS server
// actions de cliente EN SERIE (medido en prod, 7-dic-2026: 6 POSTs seguidos,
// ~3,4 s en total — cada uno arrancaba justo al acabar el anterior):
// getUserAlertsResult + getTelegramStatus + getRecentTriggeredAlerts
// (AlertsManager) y getTelegramSubscriptions + getEmailAlertStatus +
// getPushStatus (panel de canales). Mismo contrato que app/api/home/*: 401
// antes de leer, {data, error} con clave genérica, no-store y Server-Timing,
// con la degradación por campo que cada componente ya tenía.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getUserAlertsResult: vi.fn(),
    getRecentTriggeredAlerts: vi.fn(),
    getTelegramStatus: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
    getEmailAlertStatus: vi.fn(),
    getPushStatus: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    getUserAlertsResult: h.getUserAlertsResult,
    getRecentTriggeredAlerts: h.getRecentTriggeredAlerts,
}));
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: h.getTelegramStatus,
    getTelegramSubscriptions: h.getTelegramSubscriptions,
}));
vi.mock('@/lib/actions/email-alerts.actions', () => ({ getEmailAlertStatus: h.getEmailAlertStatus }));
vi.mock('@/lib/actions/push.actions', () => ({ getPushStatus: h.getPushStatus }));

import { GET as overviewGET } from '@/app/api/alerts/overview/route';
import { GET as channelsGET } from '@/app/api/alerts/delivery-channels/route';
import { AuthenticationError } from '@/lib/types/errors';

const result = { ok: true, alerts: [] };
const telegramStatus = { enabled: true, has_bot_token: true, has_chat_id: true, configured: true, bot_username: 'GerarAI_bot' };
const recent = [{ id: 1, title: 'Aviso sintético' }];
const subs = [{ event_type: 'price_alert', enabled: true, chat_id: '123456' }];
const emailStatus = { configured: true, preferences: [] };
const pushStatus = { configured: true, public_key: 'k', preferences: [] };

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
    h.getUserAlertsResult.mockResolvedValue(result);
    h.getRecentTriggeredAlerts.mockResolvedValue(recent);
    h.getTelegramStatus.mockResolvedValue(telegramStatus);
    h.getTelegramSubscriptions.mockResolvedValue(subs);
    h.getEmailAlertStatus.mockResolvedValue(emailStatus);
    h.getPushStatus.mockResolvedValue(pushStatus);
});

describe('GET /api/alerts/overview', () => {
    it('sin sesión responde 401 y no llama al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await overviewGET();
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getUserAlertsResult).not.toHaveBeenCalled();
        expect(h.getTelegramStatus).not.toHaveBeenCalled();
        expect(h.getRecentTriggeredAlerts).not.toHaveBeenCalled();
    });

    it('devuelve alertas, Telegram y disparadas recientes en una respuesta', async () => {
        const res = await overviewGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({
            data: { result, telegramStatus, recent },
            error: null,
        });
        expect(h.getRecentTriggeredAlerts).toHaveBeenCalledWith(10);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
    });

    it('las tres lecturas arrancan a la vez (Promise.all, no en serie)', async () => {
        const order: string[] = [];
        h.getUserAlertsResult.mockImplementation(() => {
            order.push('alerts-start');
            return new Promise((resolve) => setTimeout(() => resolve(result), 20));
        });
        h.getTelegramStatus.mockImplementation(() => {
            order.push('telegram-start');
            return new Promise((resolve) => setTimeout(() => resolve(telegramStatus), 20));
        });
        h.getRecentTriggeredAlerts.mockImplementation(() => {
            order.push('recent-start');
            return Promise.resolve(recent);
        });
        await overviewGET();
        expect(order).toEqual(['alerts-start', 'telegram-start', 'recent-start']);
    });

    it('Telegram caído degrada a null y disparadas caídas a [] sin tumbar las alertas', async () => {
        h.getTelegramStatus.mockRejectedValue(new Error('backend 502'));
        h.getRecentTriggeredAlerts.mockRejectedValue(new Error('backend 502'));
        const res = await overviewGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ data: { result, telegramStatus: null, recent: [] }, error: null });
    });

    it('alertas caídas (throw): sección degradada con clave genérica, nunca el error crudo', async () => {
        h.getUserAlertsResult.mockRejectedValue(new Error('alerts 502 upstream'));
        const res = await overviewGET();
        const body = await res.json();
        expect(body.data).toEqual({ result: null, telegramStatus: null, recent: [] });
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('alerts');
    });

    it('un resultado de negocio !ok (session/forbidden/rate) viaja en data, no como error de sección', async () => {
        const denied = { ok: false, cause: 'forbidden' };
        h.getUserAlertsResult.mockResolvedValue(denied);
        const res = await overviewGET();
        expect(await res.json()).toEqual({ data: { result: denied, telegramStatus, recent }, error: null });
    });
});

describe('GET /api/alerts/delivery-channels', () => {
    it('sin sesión responde 401 y no llama al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await channelsGET();
        expect(res.status).toBe(401);
        expect(h.getTelegramSubscriptions).not.toHaveBeenCalled();
        expect(h.getEmailAlertStatus).not.toHaveBeenCalled();
        expect(h.getPushStatus).not.toHaveBeenCalled();
    });

    it('devuelve suscripciones de Telegram, correo y push en una respuesta', async () => {
        const res = await channelsGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({
            data: { telegramSubs: subs, emailStatus, pushStatus },
            error: null,
        });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('un canal caído degrada a null sin tumbar los demás', async () => {
        h.getEmailAlertStatus.mockRejectedValue(new Error('smtp down'));
        const res = await channelsGET();
        expect(await res.json()).toEqual({
            data: { telegramSubs: subs, emailStatus: null, pushStatus },
            error: null,
        });
    });
});
