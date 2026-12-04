import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

const { listAutoApproved, revokeAutoApproved, incrementCounter } = vi.hoisted(() => ({
    listAutoApproved: vi.fn(), revokeAutoApproved: vi.fn(), incrementCounter: vi.fn(),
}));
vi.mock('@/lib/auth/signup-gate-store', () => ({ listAutoApproved, revokeAutoApproved, incrementCounter }));

import { GET, POST } from '@/app/api/admin/signup-gate/auto-approved/route';
import { createAdminListToken } from '@/lib/auth/account-approval';
import { createGateAdminToken } from '@/lib/auth/signup-gate';

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';
const good = () => createGateAdminToken({ secret: SECRET });
const req = (method: string, token: string | null, body?: unknown, contentType: string | null = 'application/json', query = '') =>
    new NextRequest(`https://app.example.invalid/api/admin/signup-gate/auto-approved${query}`, {
        method,
        headers: {
            'x-forwarded-for': '203.0.113.7',
            ...(token ? { authorization: `Bearer ${token}` } : {}),
            ...(contentType ? { 'content-type': contentType } : {}),
        },
        ...(body === undefined ? {} : { body: typeof body === 'string' ? body : JSON.stringify(body) }),
    });

beforeEach(() => {
    vi.clearAllMocks();
    process.env.BETTER_AUTH_SECRET = SECRET;
    incrementCounter.mockResolvedValue(1);
    listAutoApproved.mockResolvedValue([{ userId: 'u1' }]);
    revokeAutoApproved.mockResolvedValue('revoked');
});

describe('listado y revocacion de autoaprobadas (endpoint)', () => {
    it('sin token, falso, caducado o del listado de pendientes: 401 sin leer ni revocar', async () => {
        const old = createGateAdminToken({ secret: SECRET, nowMs: Date.now() - 2 * 24 * 3600 * 1000 });
        for (const t of [null, 'x.y.z', `${good()}0`, old, createAdminListToken({ secret: SECRET })]) {
            expect((await GET(req('GET', t))).status).toBe(401);
            expect((await POST(req('POST', t, { userId: 'u1' }))).status).toBe(401);
        }
        expect(listAutoApproved).not.toHaveBeenCalled();
        expect(revokeAutoApproved).not.toHaveBeenCalled();
    });
    it('el token en la URL no vale', async () => {
        expect((await POST(req('POST', null, { userId: 'u1' }, 'application/json', `?token=${good()}`))).status).toBe(401);
        expect(revokeAutoApproved).not.toHaveBeenCalled();
    });
    it('limita intentos fallidos: 429', async () => {
        incrementCounter.mockResolvedValue(11);
        expect((await GET(req('GET', null))).status).toBe(429);
    });
    it('GET devuelve la lista sin cache; fallo de Mongo = 503', async () => {
        const res = await GET(req('GET', good()));
        expect(res.status).toBe(200);
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(await res.json()).toEqual({ accounts: [{ userId: 'u1' }] });
        listAutoApproved.mockRejectedValue(new Error('mongo'));
        expect((await GET(req('GET', good()))).status).toBe(503);
    });
    it('POST exige JSON (415) y revoca con el userId del cuerpo', async () => {
        expect((await POST(req('POST', good(), 'userId=u1', 'text/plain'))).status).toBe(415);
        expect((await POST(req('POST', good(), { userId: 'u1' }, null))).status).toBe(415);
        expect(revokeAutoApproved).not.toHaveBeenCalled();
        const res = await POST(req('POST', good(), { userId: 'u1' }));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ revoked: true, userId: 'u1' });
        expect(revokeAutoApproved).toHaveBeenCalledWith('u1');
    });
    it('registro de aprobacion sin marcar aplicada: 200 con aviso explicito', async () => {
        revokeAutoApproved.mockResolvedValue('revoked_record_not_finalized');
        const res = await POST(req('POST', good(), { userId: 'u1' }));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ revoked: true, userId: 'u1', warning: 'approval_record_not_finalized' });
    });
    it.each([['invalid_id', 400], ['not_auto_approved', 404], ['not_found', 404], ['not_active', 409]])('resultado %s -> %i', async (result, status) => {
        revokeAutoApproved.mockResolvedValue(result);
        const res = await POST(req('POST', good(), { userId: 'u1' }));
        expect(res.status).toBe(status);
        expect(await res.json()).toEqual({ error: result });
    });
    it('cuerpo roto llega como userId indefinido y Mongo caido = 503', async () => {
        revokeAutoApproved.mockResolvedValue('invalid_id');
        expect((await POST(req('POST', good(), '{rota'))).status).toBe(400);
        expect(revokeAutoApproved).toHaveBeenCalledWith(undefined);
        revokeAutoApproved.mockRejectedValue(new Error('mongo'));
        expect((await POST(req('POST', good(), { userId: 'u1' }))).status).toBe(503);
    });
});
