import { afterEach, beforeEach, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ auth: vi.fn(), read: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.auth }));
vi.mock('@/lib/actions/alerts.actions', () => ({ getAlertInbox: mocks.read }));
import { GET } from '@/app/api/alerts/inbox/route';
import { fetchAlertInbox } from '@/lib/alerts/alerts-inbox-fetch';
import { AppError, AuthenticationError } from '@/lib/types/errors';

const local = 'http://local.test';
const inbox = `${local}/api/alerts/inbox?offset=0&priority_only=true`;
beforeEach(() => {
    mocks.auth.mockReset().mockResolvedValue({ id: 'fixture' });
    mocks.read.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

it('conserva el 403 y la categoría en el lector, sin exponer el error del motor', async () => {
    mocks.read.mockRejectedValueOnce(new AppError('Forbidden: fixture diagnostic', 'RESEARCH_API_ERROR', 403));
    const res = await GET(new Request(inbox));
    expect(res.status).toBe(403);
    expect(res.headers.get('Cache-Control')).toBe('no-store');
    expect(await res.clone().json()).toEqual({ data: null, error: 'ui.sectionError.session' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(res));
    await expect(fetchAlertInbox(0, true)).rejects.toThrow('alert inbox http 403');
});

it('conserva el 401 por falta de sesión local y no consulta el motor', async () => {
    mocks.auth.mockRejectedValueOnce(new AuthenticationError());
    const res = await GET(new Request(inbox));
    expect(res.status).toBe(401);
    expect(res.headers.get('Cache-Control')).toBe('no-store');
    expect(mocks.read).not.toHaveBeenCalled();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(res));
    await expect(fetchAlertInbox(0, true)).rejects.toThrow('alert inbox http 401');
});

it('un 401 del motor no acredita una sesión caducada', async () => {
    mocks.read.mockRejectedValueOnce(new AppError('Unauthorized: fixture diagnostic', 'RESEARCH_API_ERROR', 401));
    const res = await GET(new Request(inbox));
    expect(res.status).toBe(200);
    expect(await res.clone().json()).toEqual({ data: null, error: 'ui.sectionError.session' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(res));
    await expect(fetchAlertInbox(0, true)).rejects.toThrow('Missing alert inbox page');
});

it('mantiene el contrato previo de límite, sin enviar el diagnóstico', async () => {
    mocks.read.mockRejectedValueOnce(new AppError('Too many requests: fixture diagnostic', 'RESEARCH_API_ERROR', 429));
    const res = await GET(new Request(inbox));
    expect(res.status).toBe(200);
    expect(await res.clone().json()).toEqual({ data: null, error: 'ui.sectionError.rateLimit' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(res));
    await expect(fetchAlertInbox(0, true)).rejects.toThrow('alert inbox http 429');
});
