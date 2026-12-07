import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
// SIN mock de '@/lib/cache/memoryTTL': la cadena real cachedFetch ->
// requestCache es lo que este test ejerce. El test hermano de
// telegram.actions.test.ts fija la clave pasada a cachedFetch, pero al
// mockear la cache nunca comprueba que dos usuarios no comparten entrada.

import { getTelegramStatus } from '@/lib/actions/telegram.actions';
import { requestCache } from '@/lib/cache/requestCache';

beforeEach(() => {
    vi.clearAllMocks();
    requestCache.clear();
});

describe('getTelegramStatus con la cache real', () => {
    it('un usuario nunca recibe el telegram-status cacheado de otro', async () => {
        // Sufijos unicos por si el singleton requestCache sobrevive entre tests.
        const suffix = crypto.randomUUID().slice(0, 8);
        const userA = `tg-cache-a-${suffix}`;
        const userB = `tg-cache-b-${suffix}`;
        const statusA = {
            enabled: true,
            has_bot_token: true,
            has_chat_id: true,
            configured: true,
            bot_username: 'GerarAI_bot',
        };
        const statusB = {
            enabled: true,
            has_bot_token: true,
            has_chat_id: false,
            configured: false,
            bot_username: 'GerarAI_bot',
        };

        // A calienta su entrada.
        requireAuthenticatedUser.mockResolvedValue({ id: userA });
        researchRequest.mockResolvedValue(statusA);
        expect(await getTelegramStatus()).toEqual(statusA);
        expect(researchRequest).toHaveBeenCalledTimes(1);

        // B NO puede recibir el estado de A: la cache real debe fallar y
        // volver a llamar al backend.
        requireAuthenticatedUser.mockResolvedValue({ id: userB });
        researchRequest.mockResolvedValue(statusB);
        expect(await getTelegramStatus()).toEqual(statusB);
        expect(researchRequest).toHaveBeenCalledTimes(2);

        // La entrada de A sigue viva y sirve a A sin nueva llamada.
        requireAuthenticatedUser.mockResolvedValue({ id: userA });
        expect(await getTelegramStatus()).toEqual(statusA);
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });
});
