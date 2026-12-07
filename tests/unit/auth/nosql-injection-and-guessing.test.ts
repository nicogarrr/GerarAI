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
    it('la regla integrada de sign-in (3 intentos / 10 s por IP) corta en el intento 4', async () => {
        process.env.AUTH_RATE_LIMIT_ENABLED = 'true';
        auth = createAuthInstance(memoryAdapter(records));
        const statuses: number[] = [];
        for (let i = 0; i < 6; i += 1) {
            statuses.push((await post('/sign-in/email', { email: 'victima@b.test', password: `intento-${i}` })).status);
        }
        expect(statuses.slice(0, 3)).toEqual([401, 401, 401]);
        expect(statuses[3]).toBe(429);
        expect(records.session).toHaveLength(0);
    });

    it('la customRule propia de /request-password-reset (3/min) corta en el intento 4', async () => {
        process.env.AUTH_RATE_LIMIT_ENABLED = 'true';
        auth = createAuthInstance(memoryAdapter(records));
        const statuses: number[] = [];
        for (let i = 0; i < 4; i += 1) {
            statuses.push((await post('/request-password-reset', { email: 'victima@b.test' })).status);
        }
        // Prueba de que las customRules del repo entran en vigor (el cupo
        // global sería 100/min; la integrada de sign-in no aplica aquí).
        expect(statuses[3]).toBe(429);
    });

    it('no hay códigos de email adivinables: la verificación está desactivada por configuración', async () => {
        // signup-policy fija requireEmailVerification=false en este
        // despliegue: el alta no emite token alguno. La superficie de
        // adivinación real es password (limitada arriba) y TOTP [leído: el
        // plugin aplica su propio freno]. Si alguien activa la verificación,
        // este test falla y toca medir longitud/entropía del token.
        const response = await post('/sign-up/email', { name: 'A', email: 'link@b.test', password: 'test-password-123', acceptTerms: true });
        expect(response.status).toBe(200);
        expect(records.verification).toHaveLength(0);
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

    it('credenciales incorrectas: 401 uniforme sin oráculo en better-auth por defecto', async () => {
        // OJO, alcance: esto mide la respuesta por defecto de better-auth.
        // El hook propio de sign-in (auth.ts, no ejercitado aquí porque
        // connectToDatabase está mockeado) devuelve 403 con código estable
        // para cuentas pendientes/rechazadas: revela existencia de esas
        // cuentas, tradeoff ACEPTADO del contrato (ver su comentario); no
        // cambiar sin Nico.
        await post('/sign-up/email', { name: 'A', email: 'existe@b.test', password: 'test-password-123', acceptTerms: true });
        const existe = await post('/sign-in/email', { email: 'existe@b.test', password: 'mal-password-999' });
        const noExiste = await post('/sign-in/email', { email: 'noexiste@b.test', password: 'mal-password-999' });
        expect(existe.status).toBe(noExiste.status);
        expect(await existe.text()).toBe(await noExiste.text());
    });
});


describe('hallazgo auditor 2: username no-string ya no crashea el plugin', () => {
    it('username operador: 400 INVALID_PROFILE_INPUT del filtro propio, no 422 del crash', async () => {
        const response = await post('/sign-up/email', { name: 'A', email: 'op2@b.test', username: { $ne: null }, password: 'test-password-123', acceptTerms: true });
        expect(response.status).toBe(400);
        const body = await response.json();
        expect(body.code).not.toBe('FAILED_TO_CREATE_USER');
        expect(records.user).toHaveLength(0);
    });

    it('displayUsername operador en update-user: 400, sin crash', async () => {
        const up = await post('/sign-up/email', { name: 'A', email: 'upd@b.test', password: 'test-password-123', acceptTerms: true });
        const cookie = up.headers.get('set-cookie') ?? '';
        const response = await auth.handler(new Request('http://localhost:3000/api/auth/update-user', {
            method: 'POST',
            headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', cookie },
            body: JSON.stringify({ displayUsername: { $gt: '' } }),
        }));
        expect(response.status).toBe(400);
    });

    it('username null (campo ausente de facto) no lo rechaza el filtro propio', async () => {
        // El filtro solo rechaza no-strings; null equivale a no enviar el
        // campo y sigue el camino normal de better-auth (alta sin username).
        const response = await post('/sign-up/email', { name: 'A', email: 'nulo@b.test', username: null, password: 'test-password-123', acceptTerms: true });
        const body = await response.json();
        expect(body.code).not.toBe('INVALID_PROFILE_INPUT');
    });

    it('control: username string válido sigue llegando al plugin y se guarda', async () => {
        const response = await post('/sign-up/email', { name: 'A', email: 'ok3@b.test', username: 'inversor_ok', password: 'test-password-123', acceptTerms: true });
        expect(response.status).toBe(200);
        expect(records.user[0].username).toBe('inversor_ok');
    });
});
