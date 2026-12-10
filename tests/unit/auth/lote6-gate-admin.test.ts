/**
 * Lote 6: denyGateAdmin (auth/signup-gate-admin), modulo que ningun test
 * importaba (cobertura 0 % medida). Fija: token con alcance `gate` autoriza
 * (null); si no, 401 con no-store y limite de 10 intentos fallidos por
 * minuto e IP (429); sin contador disponible el rechazo sigue siendo 401.
 */
import { describe, expect, it, vi, beforeEach } from 'vitest';

vi.mock('next/server', () => ({
    NextRequest: class {},
    NextResponse: {
        json: (body: unknown, init?: { status?: number; headers?: Record<string, string> }) => ({ body, init }),
    },
}));

const verifyGateAdminToken = vi.fn<(token: string | null, secret: string | undefined) => boolean>();
const gateClientIp = vi.fn<(headers: unknown) => string | null>();
const hashIp = vi.fn<(ip: string, secret: string) => string>(() => 'iphash');
const incrementCounter = vi.fn<(key: string, windowMs: number) => Promise<number>>();

vi.mock('@/lib/auth/signup-gate', () => ({ verifyGateAdminToken: (t: string | null, s: string | undefined) => verifyGateAdminToken(t, s) }));
vi.mock('@/lib/auth/signup-gate-hook', () => ({ gateClientIp: (h: unknown) => gateClientIp(h) }));
vi.mock('@/lib/access-request-ip', () => ({ hashIp: (ip: string, s: string) => hashIp(ip, s) }));
vi.mock('@/lib/auth/signup-gate-store', () => ({ incrementCounter: (k: string, w: number) => incrementCounter(k, w) }));

import { denyGateAdmin, GATE_ADMIN_NO_STORE } from '@/lib/auth/signup-gate-admin';

const request = (authorization?: string) => ({
    headers: new Headers(authorization ? { authorization } : {}),
}) as never;

beforeEach(() => {
    vi.clearAllMocks();
    gateClientIp.mockReturnValue('1.2.3.4');
    incrementCounter.mockResolvedValue(1);
});

describe('denyGateAdmin', () => {
    it('token valido con alcance gate: autorizado (null), sin contar intentos', async () => {
        verifyGateAdminToken.mockReturnValue(true);
        expect(await denyGateAdmin(request('Bearer token-bueno'))).toBeNull();
        expect(incrementCounter).not.toHaveBeenCalled();
    });

    it('sin cabecera o sin Bearer: 401 con no-store y cuenta el fallo', async () => {
        verifyGateAdminToken.mockReturnValue(false);
        const sinHeader = await denyGateAdmin(request());
        expect(sinHeader).toMatchObject({ body: { error: 'unauthorized' }, init: { status: 401, headers: GATE_ADMIN_NO_STORE } });
        const noBearer = await denyGateAdmin(request('Basic xyz'));
        expect(noBearer).toMatchObject({ init: { status: 401 } });
        expect(incrementCounter).toHaveBeenCalledTimes(2);
        // El contador se clava por IP-hasheada y minuto.
        const key = incrementCounter.mock.calls[0][0];
        expect(key).toMatch(/^gateadmin:iphash:\d+$/);
    });

    it('token malo: 401 igualmente', async () => {
        verifyGateAdminToken.mockReturnValue(false);
        expect(await denyGateAdmin(request('Bearer token-malo'))).toMatchObject({ init: { status: 401 } });
    });

    it('mas de 10 fallos en el minuto: 429', async () => {
        verifyGateAdminToken.mockReturnValue(false);
        incrementCounter.mockResolvedValue(11);
        expect(await denyGateAdmin(request())).toMatchObject({ body: { error: 'rate_limited' }, init: { status: 429, headers: GATE_ADMIN_NO_STORE } });
        incrementCounter.mockResolvedValue(10);
        expect(await denyGateAdmin(request())).toMatchObject({ init: { status: 401 } });
    });

    it('sin contador disponible: el rechazo sigue siendo 401', async () => {
        verifyGateAdminToken.mockReturnValue(false);
        incrementCounter.mockRejectedValue(new Error('mongo caido'));
        expect(await denyGateAdmin(request())).toMatchObject({ init: { status: 401 } });
    });

    it('IP desconocida: se hashea "unknown"', async () => {
        verifyGateAdminToken.mockReturnValue(false);
        gateClientIp.mockReturnValue(null);
        await denyGateAdmin(request());
        expect(hashIp).toHaveBeenCalledWith('unknown', expect.anything());
    });
});
