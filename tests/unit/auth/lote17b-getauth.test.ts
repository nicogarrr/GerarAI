// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ connect: vi.fn() }));
vi.mock('@/database/mongoose', () => ({ connectToDatabase: mocks.connect }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(), notifyAccountApproved: vi.fn() }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn() } }));

/** getAuth es singleton por modulo: cada caso importa una copia fresca. */
async function freshGetAuth() {
    vi.resetModules();
    const mod = await import('@/lib/better-auth/auth');
    return mod.getAuth;
}

beforeEach(() => {
    mocks.connect.mockReset();
    // env.ts no carga dotenv en fase de build: el secreto tiene que estar ya en el entorno.
    process.env.BETTER_AUTH_SECRET = process.env.BETTER_AUTH_SECRET ?? 'lote17-secret-fixture-0123456789abcdef';
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
});
afterEach(() => { delete process.env.NEXT_PHASE; });

describe('lote 17b: getAuth, arranque y errores de MongoDB', () => {
    it('sin conexion fuera de build: DatabaseError, no una instancia coja', async () => {
        mocks.connect.mockResolvedValue(null);
        const getAuth = await freshGetAuth();
        await expect(getAuth()).rejects.toThrow('MongoDB connection is required at runtime');
    });

    it('sin conexion durante el build de Next: instancia sin base de datos', async () => {
        process.env.NEXT_PHASE = 'phase-production-build';
        mocks.connect.mockResolvedValue(null);
        const getAuth = await freshGetAuth();
        const auth = await getAuth();
        expect(auth).toBeTruthy();
        expect(typeof auth.handler).toBe('function');
    });

    it('conexion sin handle nativo de driver: DatabaseError (la causa conserva el detalle)', async () => {
        mocks.connect.mockResolvedValue({ connection: {} });
        const getAuth = await freshGetAuth();
        const fallo = await getAuth().catch((e) => e);
        expect(fallo.message).toBe('MongoDB connection is required at runtime');
        expect(fallo.cause?.message ?? fallo.originalError?.message).toBe('MongoDB native database handle is not available');
    });

    it('conexion sana: crea la instancia con adaptador y la cachea (segunda llamada no reconecta)', async () => {
        const db = { collection: () => ({ createIndex: vi.fn(async () => 'ok') }) };
        mocks.connect.mockResolvedValue({ connection: { db } });
        const getAuth = await freshGetAuth();
        const first = await getAuth();
        const second = await getAuth();
        expect(second).toBe(first);
        expect(mocks.connect).toHaveBeenCalledTimes(1);
    });

    it('error de red Mongo: consola con pasos de solucion + DatabaseError', async () => {
        mocks.connect.mockRejectedValue(new Error('could not connect to server'));
        const getAuth = await freshGetAuth();
        await expect(getAuth()).rejects.toThrow('MongoDB connection is required at runtime');
        expect(console.error).toHaveBeenCalledWith(expect.stringContaining('MongoDB Atlas'));
    });

    it('error no Mongo: se propaga tal cual, sin disfrazarlo', async () => {
        mocks.connect.mockRejectedValue(new Error('fallo interno cualquiera'));
        const getAuth = await freshGetAuth();
        await expect(getAuth()).rejects.toThrow('fallo interno cualquiera');
        expect(console.error).not.toHaveBeenCalledWith(expect.stringContaining('MongoDB Atlas'));
    });
});

describe('lote 17b: politica de alta en produccion (importacion fresca con env)', () => {
    const ENV_KEYS = ['NODE_ENV', 'SIGNUP_ALLOWLIST', 'REQUIRE_EMAIL_VERIFICATION', 'SIGNUP_AUTO_APPROVE', 'RESEARCH_AUTH_REQUIRED', 'ALLOW_PUBLIC_SIGNUP'] as const;
    let saved: Record<string, string | undefined>;
    beforeEach(() => { saved = Object.fromEntries(ENV_KEYS.map((k) => [k, process.env[k]])); });
    afterEach(() => {
        for (const k of ENV_KEYS) {
            if (saved[k] === undefined) delete process.env[k]; else (process.env as Record<string, string | undefined>)[k] = saved[k];
        }
    });

    it('produccion con allowlist: avisa en el arranque y el alta de un no invitado es 403 SIGNUP_NOT_INVITED', async () => {
        (process.env as Record<string, string | undefined>).NODE_ENV = 'production';
        process.env.ALLOW_PUBLIC_SIGNUP = 'false'; // la allowlist solo manda con el alta publica cerrada
        process.env.SIGNUP_ALLOWLIST = 'invited@example.test';
        process.env.REQUIRE_EMAIL_VERIFICATION = 'true';
        process.env.SIGNUP_AUTO_APPROVE = '1'; // en produccion se ignora (warn)
        process.env.RESEARCH_AUTH_REQUIRED = 'false'; // env.ts exige su secreto en produccion; no es lo que se prueba aqui
        vi.resetModules();
        const { createAuthInstance } = await import('@/lib/better-auth/auth');
        expect(console.warn).toHaveBeenCalledWith(expect.stringContaining('REQUIRE_EMAIL_VERIFICATION'));
        expect(console.warn).toHaveBeenCalledWith(expect.stringContaining('SIGNUP_AUTO_APPROVE ignorado'));
        const { memoryAdapter } = await import('better-auth/adapters/memory');
        const records: Record<string, Array<Record<string, unknown>>> = { user: [], session: [], account: [], verification: [], rateLimit: [] };
        const auth = createAuthInstance(memoryAdapter(records));
        const res = await auth.handler(new Request('http://localhost:3000/api/auth/sign-up/email', {
            method: 'POST',
            headers: { 'content-type': 'application/json', origin: 'http://localhost:3000' },
            body: JSON.stringify({ name: 'Rando', email: 'rando@example.test', password: 'rando-fixture-pass', acceptTerms: true }),
        }));
        expect(res.status).toBe(403);
        expect((await res.json()).code).toBe('SIGNUP_NOT_INVITED');
        expect(records.user).toHaveLength(0);
    });

    it('SIGNUP_AUTO_APPROVE en test: el alta autoaprueba, crea sesion y el hook after no corre', async () => {
        process.env.SIGNUP_AUTO_APPROVE = '1';
        vi.resetModules();
        const { createAuthInstance } = await import('@/lib/better-auth/auth');
        const { memoryAdapter } = await import('better-auth/adapters/memory');
        const records: Record<string, Array<Record<string, unknown>>> = { user: [], session: [], account: [], verification: [], rateLimit: [] };
        const auth = createAuthInstance(memoryAdapter(records));
        const res = await auth.handler(new Request('http://localhost:3000/api/auth/sign-up/email', {
            method: 'POST',
            headers: { 'content-type': 'application/json', origin: 'http://localhost:3000' },
            body: JSON.stringify({ name: 'Auto', email: 'auto@example.test', password: 'auto-fixture-pass', acceptTerms: true }),
        }));
        expect(res.status).toBe(200);
        expect(records.user[0].accountStatus).toBe('approved');
        expect(res.headers.get('set-cookie')).toBeTruthy();
        expect(records.session).toHaveLength(1);
    });

    it('getAuth sin BETTER_AUTH_SECRET: error claro en arranque', async () => {
        vi.resetModules();
        vi.doMock('@/lib/env', () => ({ env: { BETTER_AUTH_SECRET: undefined, BETTER_AUTH_URL: '', VERCEL_URL: '', NODE_ENV: 'test' } }));
        try {
            const { getAuth } = await import('@/lib/better-auth/auth');
            await expect(getAuth()).rejects.toThrow('BETTER_AUTH_SECRET is required');
        } finally {
            vi.doUnmock('@/lib/env');
        }
    });
});
