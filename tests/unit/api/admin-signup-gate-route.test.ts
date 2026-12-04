import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

const { readSwitchMode, writeSwitchMode, incrementCounter } = vi.hoisted(() => ({
    readSwitchMode: vi.fn(), writeSwitchMode: vi.fn(), incrementCounter: vi.fn(),
}));
vi.mock('@/lib/auth/signup-gate-store', () => ({ readSwitchMode, writeSwitchMode, incrementCounter }));

import { GET, POST } from '@/app/api/admin/signup-gate/route';
import { createAdminListToken } from '@/lib/auth/account-approval';
import { createGateAdminToken } from '@/lib/auth/signup-gate';

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';
const good = () => createGateAdminToken({ secret: SECRET });
const req = (method: string, token: string | null, body?: unknown, contentType: string | null = 'application/json', query = '') =>
    new NextRequest(`https://app.example.invalid/api/admin/signup-gate${query}`, {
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
    readSwitchMode.mockResolvedValue('auto');
    writeSwitchMode.mockResolvedValue(undefined);
    incrementCounter.mockResolvedValue(1);
});

describe('kill switch de autoaprobacion (endpoint)', () => {
    it('sin token, token falso, caducado o del listado de pendientes: 401 sin leer ni escribir', async () => {
        const old = createGateAdminToken({ secret: SECRET, nowMs: Date.now() - 2 * 24 * 3600 * 1000 });
        const listToken = createAdminListToken({ secret: SECRET });
        for (const t of [null, 'x.y.z', `${good()}0`, old, listToken]) {
            expect((await GET(req('GET', t))).status).toBe(401);
            expect((await POST(req('POST', t, { mode: 'pending' }))).status).toBe(401);
        }
        expect(readSwitchMode).not.toHaveBeenCalled();
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('el token en la URL no vale', async () => {
        expect((await POST(req('POST', null, { mode: 'pending' }, 'application/json', `?token=${good()}`))).status).toBe(401);
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('limita los intentos fallidos: pasado el tope responde 429', async () => {
        incrementCounter.mockResolvedValue(11);
        expect((await GET(req('GET', 'mal'))).status).toBe(429);
        incrementCounter.mockResolvedValue(10);
        expect((await GET(req('GET', 'mal'))).status).toBe(401);
        expect(incrementCounter.mock.calls[0][0]).toMatch(/^gateadmin:/);
    });
    it('un token valido no gasta intentos fallidos', async () => {
        await GET(req('GET', good()));
        expect(incrementCounter).not.toHaveBeenCalled();
    });
    it('GET devuelve el modo con no-store', async () => {
        const res = await GET(req('GET', good()));
        expect(await res.json()).toEqual({ mode: 'auto' });
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(readSwitchMode).toHaveBeenCalledWith(0);
    });
    it('POST pending y auto escriben el modo', async () => {
        expect(await (await POST(req('POST', good(), { mode: 'pending' }))).json()).toEqual({ mode: 'pending' });
        expect(writeSwitchMode).toHaveBeenLastCalledWith('pending');
        await POST(req('POST', good(), { mode: 'auto' }));
        expect(writeSwitchMode).toHaveBeenLastCalledWith('auto');
    });
    it('exige content-type JSON (415)', async () => {
        for (const ct of ['text/plain', 'application/x-www-form-urlencoded', null]) {
            expect((await POST(req('POST', good(), { mode: 'pending' }, ct))).status).toBe(415);
        }
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('modo invalido o cuerpo roto: 400 sin escribir', async () => {
        for (const body of [{ mode: 'approved' }, { mode: 1 }, {}, 'no-json']) {
            expect((await POST(req('POST', good(), body))).status).toBe(400);
        }
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('si Mongo falla al escribir responde 503, no 200', async () => {
        writeSwitchMode.mockRejectedValue(new Error('mongo'));
        expect((await POST(req('POST', good(), { mode: 'pending' }))).status).toBe(503);
    });
});
