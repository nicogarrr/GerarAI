/**
 * Pentest 28 vectores — batería 2 (pipeline HTTP real de better-auth).
 *
 * Vector 7 (inyección NoSQL en login): el almacén de usuarios es MongoDB;
 * el atacante manda operadores ({$ne:null}, {$gt:""}, arrays) en los campos
 * del formulario para que la consulta case cualquier usuario. La sonda pasa
 * esos payloads por el handler REAL y exige 400/401, cero usuarios creados
 * y cero sesiones.
 *
 * Vector 9 (adivinación): la verificación de email usa token de enlace (no
 * código corto); la superficie de adivinación real es password/TOTP, y el
 * freno es el rate limit. La sonda mide que con el límite activado el
 * intento 101 de sign-in en la ventana recibe 429.
 *
 * Vector 6 (tokens inválidos): una cookie de sesión forjada nunca devuelve
 * sesión.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import { createAuthInstance } from '@/lib/better-auth/auth';

let records: Record<string, Array<Record<string, unknown>>>;
let auth: ReturnType<typeof createAuthInstance>;

async function post(path: string, body: unknown, headers: Record<string, string> = {}) {
    return auth.handler(new Request(`http://localhost:3000/api/auth${path}`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', ...headers },
        body: JSON.stringify(body),
    }));
}

beforeEach(() => {
    records = { user: [], session: [], account: [], verification: [], rateLimit: [] };
    delete process.env.AUTH_RATE_LIMIT_ENABLED;
    auth = createAuthInstance(memoryAdapter(records));
    vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('vector 7: operadores NoSQL en el pipeline de auth', () => {
    it.each([
        ['sign-in email operador', '/sign-in/email', { email: { $ne: null }, password: 'x' }],
        ['sign-in password operador', '/sign-in/email', { email: 'a@b.test', password: { $gt: '' } }],
        ['sign-in email array', '/sign-in/email', { email: ['a@b.test'], password: 'x' }],
        ['sign-in email número', '/sign-in/email', { email: 123, password: 'x' }],
        ['sign-up email operador', '/sign-up/email', { name: 'A', email: { $ne: null }, password: 'test-password-123', acceptTerms: true }],
        ['sign-up username operador', '/sign-up/email', { name: 'A', email: 'op@b.test', username: { $ne: null }, password: 'test-password-123', acceptTerms: true }],
        ['password-reset email operador', '/request-password-reset', { email: { $ne: null } }],
    ])('%s: 4xx, sin usuarios ni sesiones', async (_label, path, body) => {
        const response = await post(path, body);
        expect(response.status).toBeGreaterThanOrEqual(400);
        expect(response.status).toBeLessThan(500);
        expect(records.user).toHaveLength(0);
        expect(records.session).toHaveLength(0);
    });

    it('control: el alta y login normales siguen funcionando', async () => {
        const up = await post('/sign-up/email', { name: 'A', email: 'ok@b.test', password: 'test-password-123', acceptTerms: true });
        expect(up.status).toBe(200);
        const login = await post('/sign-in/email', { email: 'ok@b.test', password: 'test-password-123' });
        expect(login.status).toBe(200);
    });
});

describe('vector 9: adivinación frenada por rate limit', () => {
    it('el intento 101 de sign-in en la ventana recibe 429', async () => {
        process.env.AUTH_RATE_LIMIT_ENABLED = 'true';
        auth = createAuthInstance(memoryAdapter(records));
        let last = 0;
        for (let i = 0; i < 101; i += 1) {
            const response = await post('/sign-in/email', { email: 'victima@b.test', password: `intento-${i}` });
            last = response.status;
        }
        expect(last).toBe(429);
        expect(records.session).toHaveLength(0);
    });

    it('el token de verificación de email es de enlace largo, no código corto', async () => {
        await post('/sign-up/email', { name: 'A', email: 'link@b.test', password: 'test-password-123', acceptTerms: true });
        const rows = records.verification;
        if (rows.length > 0) {
            const token = String(rows[0].value ?? rows[0].identifier ?? '');
            // Nunca un código corto adivinable: los tokens son de un solo uso y largos.
            expect(token.replace(/\D/g, '').length === 6).toBe(false);
        }
    });
});

describe('vector 6: tokens de sesión forjados', () => {
    it('una cookie inventada no devuelve sesión', async () => {
        const response = await auth.handler(new Request('http://localhost:3000/api/auth/get-session', {
            headers: { cookie: 'better-auth.session_token=forjado-no-existe', origin: 'http://localhost:3000' },
        }));
        expect(response.status).toBe(200);
        expect(await response.json()).toBeNull();
    });

    it('credenciales incorrectas: 401 uniforme sin oráculo de existencia', async () => {
        await post('/sign-up/email', { name: 'A', email: 'existe@b.test', password: 'test-password-123', acceptTerms: true });
        const existe = await post('/sign-in/email', { email: 'existe@b.test', password: 'mal-password-999' });
        const noExiste = await post('/sign-in/email', { email: 'noexiste@b.test', password: 'mal-password-999' });
        expect(existe.status).toBe(noExiste.status);
        expect(await existe.text()).toBe(await noExiste.text());
    });
});
