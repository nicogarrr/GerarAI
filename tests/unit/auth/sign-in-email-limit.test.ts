/**
 * Freno por CUENTA al credential stuffing (pentest vector 9, decisión de
 * main/Nico): /sign-in/email admite como mucho 10 intentos por email
 * normalizado en ventana deslizante de 15 min, además del límite por IP
 * (customRule 10/min). Ventana corta, sin bloqueo permanente.
 *
 * Red→green: los tests del hook corren contra la pipeline real de better-auth.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import { createAuthInstance } from '@/lib/better-auth/auth';
import { normalizeSignInEmail, resetSignInEmailAttempts, signInEmailLimited } from '@/lib/auth/sign-in-attempt-limit';

let records: Record<string, Array<Record<string, unknown>>>;
let auth: ReturnType<typeof createAuthInstance>;

async function signIn(email: unknown, password = 'cualquiera-123') {
    return auth.handler(new Request('http://localhost:3000/api/auth/sign-in/email', {
        method: 'POST',
        headers: { 'content-type': 'application/json', origin: 'http://localhost:3000' },
        body: JSON.stringify({ email, password }),
    }));
}

beforeEach(() => {
    records = { user: [], session: [], account: [], verification: [], rateLimit: [] };
    delete process.env.AUTH_RATE_LIMIT_ENABLED;
    resetSignInEmailAttempts();
    auth = createAuthInstance(memoryAdapter(records));
    vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('contador por email (unidad)', () => {
    it('el intento 11 en la ventana se rechaza; el 10 no', () => {
        for (let i = 0; i < 10; i += 1) expect(signInEmailLimited('a@b.test', 1_000 + i)).toBe(false);
        expect(signInEmailLimited('a@b.test', 2_000)).toBe(true);
    });

    it('la ventana es corta: pasados 15 min vuelve a admitir', () => {
        for (let i = 0; i < 10; i += 1) signInEmailLimited('a@b.test', 1_000);
        expect(signInEmailLimited('a@b.test', 1_000 + 15 * 60 * 1000 + 1)).toBe(false);
    });

    it('un email no consume el cupo de otro', () => {
        for (let i = 0; i < 10; i += 1) signInEmailLimited('victima@b.test', 1_000 + i);
        expect(signInEmailLimited('otra@b.test', 2_000)).toBe(false);
    });

    it('normaliza como el pipeline: null para no-strings', () => {
        expect(normalizeSignInEmail('  A@B.Test ')).toBe('a@b.test');
        expect(normalizeSignInEmail({ $ne: null })).toBeNull();
        expect(normalizeSignInEmail('')).toBeNull();
    });
});

describe('hook en la pipeline real', () => {
    it('el intento 11 por email recibe 429 aunque pasen >10 s entre intentos (descarta la regla por IP)', async () => {
        process.env.AUTH_RATE_LIMIT_ENABLED = 'true';
        resetSignInEmailAttempts();
        auth = createAuthInstance(memoryAdapter(records));
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const statuses: number[] = [];
            for (let i = 0; i < 11; i += 1) {
                statuses.push((await signIn('victima@b.test', `intento-${i}`)).status);
                // 11 s entre intentos: la ventana integrada de 10 s ya expiró;
                // si hay 429 solo puede venir del freno por email (15 min).
                vi.setSystemTime(Date.now() + 11_000);
            }
            expect(statuses.slice(0, 10)).toEqual(Array(10).fill(401));
            expect(statuses[10]).toBe(429);
        } finally {
            vi.useRealTimers();
        }
        expect(records.session).toHaveLength(0);
    });

    it('mayúsculas y espacios cuentan como la misma cuenta', async () => {
        for (let i = 0; i < 10; i += 1) await signIn('Victima@b.test', `intento-${i}`);
        expect((await signIn('  victima@b.test  ')).status).toBe(429);
    });

    it('otro email no queda bloqueado por el ataque a la víctima', async () => {
        for (let i = 0; i < 11; i += 1) await signIn('victima@b.test', `intento-${i}`);
        expect((await signIn('otra@b.test')).status).toBe(401);
    });

    it('la regla integrada por IP (3/10 s) corta en el intento 4 aunque cada email sea distinto', async () => {
        process.env.AUTH_RATE_LIMIT_ENABLED = 'true';
        resetSignInEmailAttempts();
        auth = createAuthInstance(memoryAdapter(records));
        const statuses: number[] = [];
        for (let i = 0; i < 6; i += 1) {
            statuses.push((await signIn(`cuenta-${i}@b.test`)).status);
        }
        // La regla por email no puede haber sido (cada email se probó una
        // vez): esto mide la integrada de better-auth por IP.
        expect(statuses.slice(0, 3)).toEqual([401, 401, 401]);
        expect(statuses[3]).toBe(429);
        expect(statuses[4]).toBe(429);
    });

    it('control: con pocos intentos la respuesta es 401, no 429', async () => {
        expect((await signIn('nadie@b.test')).status).toBe(401);
    });
});
