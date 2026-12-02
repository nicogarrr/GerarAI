import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser, cachedFetch } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    cachedFetch: vi.fn((_key: string, fetcher: () => Promise<unknown>) => fetcher()),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));

import { AppError } from '@/lib/types/errors';
import {
    confirmTelegramLink,
    getTelegramLinkStatus,
    getTelegramStatus,
    getTelegramSubscriptions,
    setTelegramSubscription,
    startTelegramLink,
} from '@/lib/actions/telegram.actions';

beforeEach(() => {
    vi.clearAllMocks();
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
});

describe('getTelegramStatus', () => {
    it('devuelve la configuración del backend tal cual, incluido el bot público', async () => {
        const status = {
            enabled: true,
            has_bot_token: true,
            has_chat_id: false,
            configured: false,
            bot_username: 'GerarAI_bot',
        };
        researchRequest.mockResolvedValue(status);

        expect(await getTelegramStatus()).toEqual(status);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-status');
    });
});

describe('getTelegramStatus caché', () => {
    it('la clave lleva el usuario: dos tenants no comparten el estado cacheado', async () => {
        researchRequest.mockResolvedValue({ enabled: false });

        await getTelegramStatus();
        const keyOne = cachedFetch.mock.calls.at(-1)?.[0];
        requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-two' });
        await getTelegramStatus();
        const keyTwo = cachedFetch.mock.calls.at(-1)?.[0];

        expect(keyOne).toBe('alerts:user:tenant-one:telegram-status');
        expect(keyTwo).toBe('alerts:user:tenant-two:telegram-status');
        expect(keyOne).not.toBe(keyTwo);
    });
});

describe('startTelegramLink', () => {
    it('crea el reto sin cuerpo y devuelve el comando', async () => {
        const link = { challenge_id: 7, command: '/link token', expires_at: '2099-01-01T00:00:00+00:00' };
        researchRequest.mockResolvedValue(link);

        expect(await startTelegramLink()).toEqual({ ok: true, link });
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-link', { method: 'POST' });
    });

    it('un fallo de sesión viaja como resultado, no como throw', async () => {
        requireAuthenticatedUser.mockRejectedValue(new AppError('sin sesión', 'AUTH_ERROR', 401));

        expect(await startTelegramLink()).toEqual({ ok: false, reason: 'session' });
        expect(researchRequest).not.toHaveBeenCalled();
    });
});

describe('getTelegramLinkStatus', () => {
    it('consulta el reto del usuario', async () => {
        researchRequest.mockResolvedValue({ chat_id: null, confirmed: false });

        expect(await getTelegramLinkStatus(7)).toEqual({ chat_id: null, confirmed: false });
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-link/7');
    });

    it('rechaza un id que no es entero positivo antes de llamar al backend', async () => {
        await expect(getTelegramLinkStatus(0)).rejects.toMatchObject({
            code: 'VALIDATION_ERROR',
            field: 'challengeId',
        });
        expect(researchRequest).not.toHaveBeenCalled();
    });
});

describe('confirmTelegramLink', () => {
    it('confirma el chat probado con el cuerpo esperado', async () => {
        researchRequest.mockResolvedValue({ chat_id: '123456', verified: true });

        expect(await confirmTelegramLink(7, '123456')).toEqual({
            ok: true,
            link: { chat_id: '123456', verified: true },
        });
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-link/7/confirm', {
            method: 'POST',
            body: JSON.stringify({ chat_id: '123456' }),
        });
    });

    it.each([
        [409, 'expired'],
        [403, 'mismatch'],
        [500, 'error'],
    ] as const)('HTTP %s se clasifica como %s', async (statusCode, reason) => {
        researchRequest.mockRejectedValue(new AppError('fallo', 'RESEARCH_API_ERROR', statusCode));

        expect(await confirmTelegramLink(7, '123456')).toEqual({ ok: false, reason });
    });

    it('no llama al backend con un chat_id que no cumple el contrato', async () => {
        expect(await confirmTelegramLink(7, '-100123')).toEqual({ ok: false, reason: 'mismatch' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('acepta 20 dígitos pero rechaza 21 (máximo del contrato)', async () => {
        const twenty = `1${'2'.repeat(19)}`;
        const twentyOne = `1${'2'.repeat(20)}`;
        researchRequest.mockResolvedValue({ chat_id: twenty, verified: true });

        expect(await confirmTelegramLink(7, twenty)).toEqual({
            ok: true,
            link: { chat_id: twenty, verified: true },
        });
        researchRequest.mockClear();

        expect(await confirmTelegramLink(7, twentyOne)).toEqual({ ok: false, reason: 'mismatch' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('rechaza un chat_id con cero inicial aunque sea numérico', async () => {
        expect(await confirmTelegramLink(7, '0123456')).toEqual({ ok: false, reason: 'mismatch' });
        expect(researchRequest).not.toHaveBeenCalled();
    });
});

describe('getTelegramSubscriptions y setTelegramSubscription', () => {
    it('consulta las suscripciones por tipo del usuario', async () => {
        const subs = [
            { event_type: 'thesis_broken', enabled: false, chat_id: '123456' },
            { event_type: 'price_alert', enabled: true, chat_id: '123456' },
        ];
        researchRequest.mockResolvedValue(subs);

        expect(await getTelegramSubscriptions()).toEqual(subs);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-subscriptions');
    });

    it('actualiza una suscripción válida con PUT y chat_id', async () => {
        const updated = { event_type: 'price_alert', enabled: true, chat_id: '123456' };
        researchRequest.mockResolvedValue(updated);

        expect(await setTelegramSubscription('price_alert', true, '123456')).toEqual(updated);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/telegram-subscriptions/price_alert', {
            method: 'PUT',
            body: JSON.stringify({ enabled: true, chat_id: '123456' }),
        });
    });

    it('rechaza eventType fuera de lista o chatId inválido antes de llamar al backend', async () => {
        await expect(setTelegramSubscription('../hack' as never, true, '123456')).rejects.toThrow();
        await expect(setTelegramSubscription('price_alert', true, '0123')).rejects.toMatchObject({
            code: 'VALIDATION_ERROR',
            field: 'chatId',
        });
        expect(researchRequest).not.toHaveBeenCalled();
    });
});
