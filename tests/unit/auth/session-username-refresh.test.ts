import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import { createAuthInstance } from '@/lib/better-auth/auth';

const input = { name: 'Old user', email: 'old@example.test', password: 'test-password-123', acceptTerms: true };
let records: Record<string, Array<Record<string, unknown>>>;
let auth: ReturnType<typeof createAuthInstance>;

async function post(path: string, body: unknown, cookie?: string) {
    return auth.handler(new Request(`http://localhost:3000/api/auth${path}`, {
        method: 'POST', headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', ...(cookie ? { cookie } : {}) },
        body: JSON.stringify(body),
    }));
}

async function getSession(cookie: string) {
    const response = await auth.handler(new Request('http://localhost:3000/api/auth/get-session', {
        headers: { cookie },
    }));
    return { status: response.status, body: await response.json() };
}

beforeEach(() => {
    records = { user: [], session: [], account: [], verification: [], rateLimit: [] };
    auth = createAuthInstance(memoryAdapter(records));
});

describe('reserva del auditor: la sesión lee el username fresco tras update-user', () => {
    it('cuenta antigua elige nombre y la MISMA cookie ya devuelve username (sin bucle)', async () => {
        await post('/sign-up/email', input);
        const login = await post('/sign-in/email', { email: input.email, password: input.password });
        const cookie = login.headers.get('set-cookie') ?? '';

        const antes = await getSession(cookie);
        expect(antes.status).toBe(200);
        expect(antes.body.user.username).toBeUndefined();

        const update = await post('/update-user', { username: 'inversor_1' }, cookie);
        expect(update.status).toBe(200);

        // La cookie original, sin refrescar, ya devuelve el nombre: la sesión
        // se lee de la base de datos (cookieCache desactivado por defecto).
        const despues = await getSession(cookie);
        expect(despues.status).toBe(200);
        expect(despues.body.user.username).toBe('inversor_1');
    });
});
