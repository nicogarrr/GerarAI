// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    requireUser: vi.fn(),
    listSessions: vi.fn(),
    getSession: vi.fn(),
    revokeSession: vi.fn(),
    revokeOtherSessions: vi.fn(),
}));

vi.mock('next/headers', () => ({ headers: async () => new Headers(), cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/better-auth/auth', () => ({
    getAuth: async () => ({
        api: {
            listSessions: m.listSessions,
            getSession: m.getSession,
            revokeSession: m.revokeSession,
            revokeOtherSessions: m.revokeOtherSessions,
        },
    }),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.requireUser }));

import { AuthenticationError } from '@/lib/types/errors';

import {
    listAccountSessions,
    revokeAccountSession,
    revokeOtherAccountSessions,
} from '@/lib/actions/sessions.actions';

const SESSIONS = [
    {
        id: 's-actual', token: 'token-actual-secreto', userId: 'u1',
        createdAt: new Date('2026-12-01T10:00:00Z'),
        updatedAt: new Date('2026-12-12T10:00:00Z'),
        expiresAt: new Date('2027-01-01T10:00:00Z'),
        ipAddress: '203.0.113.7', userAgent: 'Mozilla/5.0 Chrome/120 Safari/537',
    },
    {
        id: 's-otra', token: 'token-otra-secreto', userId: 'u1',
        createdAt: new Date('2026-11-01T10:00:00Z'),
        updatedAt: new Date('2026-12-10T10:00:00Z'),
        expiresAt: new Date('2026-12-20T10:00:00Z'),
        ipAddress: null, userAgent: null,
    },
];

beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    m.requireUser.mockResolvedValue({ id: 'u1', email: 'nico@example.com' });
    m.listSessions.mockResolvedValue(SESSIONS);
    m.getSession.mockResolvedValue({ session: { id: 's-actual', token: 'token-actual-secreto' } });
    m.revokeSession.mockResolvedValue({ status: true });
    m.revokeOtherSessions.mockResolvedValue({ status: true });
});
afterEach(() => {
    Object.values(m).forEach((f) => f.mockReset());
});

describe('listAccountSessions', () => {
    it('una sesión caducada devuelve un resultado controlado y no consulta dispositivos', async () => {
        m.requireUser.mockRejectedValueOnce(new AuthenticationError('User not authenticated'));
        await expect(listAccountSessions()).resolves.toMatchObject({ success: false, sessions: [] });
        expect(m.listSessions).not.toHaveBeenCalled();
        expect(m.getSession).not.toHaveBeenCalled();
    });
    it('marca la actual, ordena por actividad y NUNCA devuelve tokens', async () => {
        const r = await listAccountSessions();
        expect(r.success).toBe(true);
        expect(r.sessions.map((s) => [s.id, s.current])).toEqual([
            ['s-actual', true],
            ['s-otra', false],
        ]);
        expect(JSON.stringify(r)).not.toContain('secreto');
        expect(r.sessions[0].ipAddress).toBe('203.0.113.7');
    });
    it('un fallo de Better Auth se declara, no se disfraza de lista vacia', async () => {
        m.listSessions.mockRejectedValueOnce(new Error('mongo down'));
        const r = await listAccountSessions();
        expect(r.success).toBe(false);
        expect(r.sessions).toEqual([]);
    });
});

describe('revokeAccountSession', () => {
    it('revoca por id resolviendo el token solo en servidor', async () => {
        const r = await revokeAccountSession('s-otra');
        expect(r.success).toBe(true);
        expect(m.revokeSession).toHaveBeenCalledWith(
            expect.objectContaining({ body: { token: 'token-otra-secreto' } }),
        );
    });
    it('un cierre confirmado no falla por no poder volver a leer la lista', async () => {
        m.listSessions.mockResolvedValueOnce(SESSIONS).mockRejectedValueOnce(new Error('refresh fixture'));
        await expect(revokeAccountSession('s-otra')).resolves.toMatchObject({
            success: true, refreshPending: true, sessions: [],
        });
        expect(m.revokeSession).toHaveBeenCalledTimes(1);
        expect(m.listSessions).toHaveBeenCalledTimes(2);
    });
    it('no anuncia cierre ni refresca si la revocación responde status=false', async () => {
        m.revokeSession.mockResolvedValueOnce({ status: false });
        await expect(revokeAccountSession('s-otra')).resolves.toMatchObject({ success: false });
        expect(m.listSessions).toHaveBeenCalledTimes(1);
    });
    it('un id ajeno o inexistente no revoca nada', async () => {
        const r = await revokeAccountSession('s-de-otro-usuario');
        expect(r.success).toBe(false);
        expect(m.revokeSession).not.toHaveBeenCalled();
    });
    it('la sesion actual no se revoca desde la lista', async () => {
        const r = await revokeAccountSession('s-actual');
        expect(r.success).toBe(false);
        expect(r.message).toContain('sesión actual');
        expect(m.revokeSession).not.toHaveBeenCalled();
    });
});

describe('revokeOtherAccountSessions', () => {
    it('cierre múltiple confirmado: ofrece refrescar sin repetir el cierre', async () => {
        m.listSessions.mockRejectedValueOnce(new Error('refresh fixture'));
        await expect(revokeOtherAccountSessions()).resolves.toMatchObject({
            success: true, refreshPending: true, sessions: [],
        });
        expect(m.revokeOtherSessions).toHaveBeenCalledTimes(1);
        expect(m.listSessions).toHaveBeenCalledTimes(1);
    });
    it('cierra las demas y devuelve la lista resultante', async () => {
        m.listSessions.mockResolvedValueOnce([SESSIONS[0]]);
        const r = await revokeOtherAccountSessions();
        expect(r.success).toBe(true);
        expect(m.revokeOtherSessions).toHaveBeenCalledTimes(1);
        expect(r.sessions).toHaveLength(1);
        expect(r.sessions[0].current).toBe(true);
    });
});
