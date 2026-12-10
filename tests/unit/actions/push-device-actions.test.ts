// Acciones de dispositivo push: cada una exige sesión y habla con SU ruta del
// backend con el método y cuerpo exactos. Mockeado todo menos el módulo real.
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser } = vi.hoisted(() => ({
    researchRequest: vi.fn(async (_path: string, _init?: unknown) => ({})),
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: (b: unknown) => JSON.stringify(b) }));

import { getPushStatus, registerPushDevice, removePushDevice } from '@/lib/actions/push.actions';

beforeEach(() => vi.clearAllMocks());

describe('acciones de dispositivo push', () => {
    it('getPushStatus exige sesión y lee /api/alerts/push/status', async () => {
        const status = { enabled: true, public_key: 'PUB', devices: 1, preferences: [] };
        researchRequest.mockResolvedValueOnce(status);
        await expect(getPushStatus()).resolves.toBe(status);
        expect(requireAuthenticatedUser).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledTimes(1);
        expect(researchRequest.mock.calls[0][0]).toBe('/api/alerts/push/status');
    });

    it('registerPushDevice publica endpoint, claves y user_agent en SU ruta', async () => {
        const input = {
            endpoint: 'https://fcm.googleapis.com/fcm/send/xyz',
            keys: { p256dh: 'AQID', auth: 'BAUG' },
            user_agent: 'Mozilla/5.0 Chrome',
        };
        await registerPushDevice(input);
        expect(requireAuthenticatedUser).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledTimes(1);
        const [path, init] = researchRequest.mock.calls[0] as [string, { method: string; body: string }];
        expect(path).toBe('/api/alerts/push/subscriptions');
        expect(init.method).toBe('POST');
        expect(JSON.parse(init.body)).toEqual(input);
    });

    it('removePushDevice envía SOLO el endpoint a la ruta de borrado', async () => {
        await removePushDevice('https://fcm.googleapis.com/fcm/send/xyz');
        expect(requireAuthenticatedUser).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledTimes(1);
        const [path, init] = researchRequest.mock.calls[0] as [string, { method: string; body: string }];
        expect(path).toBe('/api/alerts/push/subscriptions/remove');
        expect(init.method).toBe('POST');
        expect(JSON.parse(init.body)).toEqual({ endpoint: 'https://fcm.googleapis.com/fcm/send/xyz' });
    });

    it('sin sesión no se habla con el backend', async () => {
        requireAuthenticatedUser.mockRejectedValueOnce(new Error('no auth'));
        await expect(getPushStatus()).rejects.toThrow('no auth');
        expect(researchRequest).not.toHaveBeenCalled();
    });
});
