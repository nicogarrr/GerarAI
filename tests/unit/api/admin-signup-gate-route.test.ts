import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

const { readSwitchMode, writeSwitchMode } = vi.hoisted(() => ({ readSwitchMode: vi.fn(), writeSwitchMode: vi.fn() }));
vi.mock('@/lib/auth/signup-gate-store', () => ({ readSwitchMode, writeSwitchMode }));

import { GET, POST } from '@/app/api/admin/signup-gate/route';
import { createAdminListToken } from '@/lib/auth/account-approval';

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';
const req = (method: string, token: string | null, body?: unknown) =>
    new NextRequest(`https://app.example.invalid/api/admin/signup-gate${token ? `?token=${token}` : ''}`, {
        method,
        ...(body === undefined ? {} : { body: typeof body === 'string' ? body : JSON.stringify(body) }),
    });

beforeEach(() => {
    vi.clearAllMocks();
    process.env.BETTER_AUTH_SECRET = SECRET;
    readSwitchMode.mockResolvedValue('auto');
    writeSwitchMode.mockResolvedValue(undefined);
});

describe('kill switch de autoaprobacion', () => {
    const token = () => createAdminListToken({ secret: SECRET });

    it('sin token o con token falso no lee ni escribe', async () => {
        for (const t of [null, 'x.y', `${token()}0`]) {
            expect((await GET(req('GET', t))).status).toBe(400);
            expect((await POST(req('POST', t, { mode: 'pending' }))).status).toBe(400);
        }
        expect(readSwitchMode).not.toHaveBeenCalled();
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('un token caducado no vale', async () => {
        const old = createAdminListToken({ secret: SECRET, nowMs: Date.now() - 8 * 24 * 3600 * 1000 });
        expect((await POST(req('POST', old, { mode: 'pending' }))).status).toBe(400);
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('GET devuelve el modo con no-store', async () => {
        const res = await GET(req('GET', token()));
        expect(await res.json()).toEqual({ mode: 'auto' });
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(readSwitchMode).toHaveBeenCalledWith(0);
    });
    it('POST pending y auto escriben el modo', async () => {
        expect(await (await POST(req('POST', token(), { mode: 'pending' }))).json()).toEqual({ mode: 'pending' });
        expect(writeSwitchMode).toHaveBeenLastCalledWith('pending');
        await POST(req('POST', token(), { mode: 'auto' }));
        expect(writeSwitchMode).toHaveBeenLastCalledWith('auto');
    });
    it('modo invalido o cuerpo roto: 400 sin escribir', async () => {
        for (const body of [{ mode: 'approved' }, { mode: 1 }, {}, 'no-json']) {
            expect((await POST(req('POST', token(), body))).status).toBe(400);
        }
        expect(writeSwitchMode).not.toHaveBeenCalled();
    });
    it('si Mongo falla al escribir responde 503, no 200', async () => {
        writeSwitchMode.mockRejectedValue(new Error('mongo'));
        expect((await POST(req('POST', token(), { mode: 'pending' }))).status).toBe(503);
    });
});
