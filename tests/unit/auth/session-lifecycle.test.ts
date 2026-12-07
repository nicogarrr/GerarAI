import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn() }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));

const { capturedResetUrls, sendResetPasswordEmail } = vi.hoisted(() => {
    const capturedResetUrls: string[] = [];
    return {
        capturedResetUrls,
        sendResetPasswordEmail: vi.fn(async ({ url }: { url: string }) => { capturedResetUrls.push(url); }),
    };
});
vi.mock('@/lib/auth/email', () => ({
    isPasswordResetEmailConfigured: () => true,
    sendPasswordResetEmail: sendResetPasswordEmail,
}));

import { createAuthInstance } from '@/lib/better-auth/auth';
import { resetSignInEmailAttempts } from '@/lib/auth/sign-in-attempt-limit';

/**
 * Ciclo de vida de la sesión contra el pipeline HTTP REAL de better-auth
 * (memoryAdapter, como username-plugin.test.ts): fijación (cada alta de
 * sesión acuña un token nuevo e impredecible), revocación (sign-out y reset
 * de contraseña matan la cookie anterior), expiración (una sesión caducada
 * no autentica) y aislamiento del paso previo al 2FA (el navegador nunca
 * recibe session_token antes del TOTP). Contraseñas y correos de fixture.
 */

const input = { name: 'Session User', email: 'session@example.test', password: 'session-fixture-pass-1', acceptTerms: true };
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
    return { status: response.status, body: await response.json(), headers: response.headers };
}

async function signUpAndSignIn(email = input.email, password = input.password) {
    await post('/sign-up/email', { ...input, email, password });
    const login = await post('/sign-in/email', { email, password });
    expect(login.status).toBe(200);
    const setCookie = login.headers.get('set-cookie') ?? '';
    const cookie = setCookie.split(';')[0];
    return { login, setCookie, cookie };
}

function expectNoSession(result: { status: number; body: unknown }, what: string) {
    const user = (result.body as { user?: unknown } | null)?.user;
    expect(user, `${what}: la cookie muerta no debe devolver usuario (HTTP ${result.status})`).toBeFalsy();
}

beforeEach(() => {
    // El freno por email (#6974) es estado de proceso: sin reiniciarlo, las
    // altas repetidas de este fichero con el mismo correo acaban en 429.
    resetSignInEmailAttempts();
    records = { user: [], session: [], account: [], verification: [], rateLimit: [], twoFactor: [] };
    auth = createAuthInstance(memoryAdapter(records));
    capturedResetUrls.length = 0;
    sendResetPasswordEmail.mockClear();
});

describe('fijación: cada sign-in acuña un token nuevo', () => {
    it('dos sign-ins consecutivos producen cookies de sesión distintas', async () => {
        const first = await signUpAndSignIn();
        const second = await post('/sign-in/email', { email: input.email, password: input.password });
        const secondCookie = (second.headers.get('set-cookie') ?? '').split(';')[0];
        expect(secondCookie).toMatch(/session_token=/);
        expect(secondCookie).not.toBe(first.cookie);
        // Las dos sesiones conviven hasta que el usuario cierra una (contrato).
        expect((await getSession(first.cookie)).body.user.email).toBe(input.email);
        expect((await getSession(secondCookie)).body.user.email).toBe(input.email);
    });

    it('la cookie de sesión es HttpOnly, SameSite=Lax y Path=/', async () => {
        const { setCookie } = await signUpAndSignIn();
        expect(setCookie).toContain('HttpOnly');
        expect(setCookie).toContain('SameSite=Lax');
        expect(setCookie).toContain('Path=/');
    });
});

describe('revocación', () => {
    it('sign-out mata la cookie en servidor: get-session ya no devuelve usuario', async () => {
        const { cookie } = await signUpAndSignIn();
        expect((await getSession(cookie)).body.user).toBeTruthy();

        const out = await post('/sign-out', {}, cookie);
        expect(out.status).toBe(200);

        expectNoSession(await getSession(cookie), 'sign-out');
        expect(records.session).toHaveLength(0);
    });

    it('sign-out de una sesión no toca las demás sesiones del usuario', async () => {
        const first = await signUpAndSignIn();
        const second = await post('/sign-in/email', { email: input.email, password: input.password });
        const secondCookie = (second.headers.get('set-cookie') ?? '').split(';')[0];

        await post('/sign-out', {}, first.cookie);

        expectNoSession(await getSession(first.cookie), 'sesión cerrada');
        expect((await getSession(secondCookie)).body.user.email).toBe(input.email);
    });

    it('un reset de contraseña revoca las sesiones vivas (cookie robada deja de servir)', async () => {
        const { cookie } = await signUpAndSignIn();

        const request = await post('/request-password-reset', { email: input.email, redirectTo: 'http://localhost:3000/sign-in' });
        expect(request.status).toBe(200);
        expect(capturedResetUrls).toHaveLength(1);
        const token = new URL(capturedResetUrls[0]).pathname.split('/').pop() ?? '';

        const reset = await post('/reset-password', { newPassword: 'session-fixture-pass-2', token });
        expect(reset.status).toBe(200);

        expectNoSession(await getSession(cookie), 'reset de contraseña');
        // Y la contraseña nueva sí entra.
        const relogin = await post('/sign-in/email', { email: input.email, password: 'session-fixture-pass-2' });
        expect(relogin.status).toBe(200);
    });

    it('un token de reset no se puede rejugar: el segundo uso es INVALID_TOKEN', async () => {
        await signUpAndSignIn();
        await post('/request-password-reset', { email: input.email, redirectTo: 'http://localhost:3000/sign-in' });
        const token = new URL(capturedResetUrls[0]).pathname.split('/').pop() ?? '';

        const first = await post('/reset-password', { newPassword: 'session-fixture-pass-3', token });
        expect(first.status).toBe(200);
        const replay = await post('/reset-password', { newPassword: 'session-fixture-pass-4', token });
        expect(replay.status).toBeGreaterThanOrEqual(400);
        // La contraseña queda como la del primer reset, no la del replay.
        const relogin = await post('/sign-in/email', { email: input.email, password: 'session-fixture-pass-3' });
        expect(relogin.status).toBe(200);
    });
});

describe('expiración', () => {
    it('la política de caducidad queda fijada: ~7 días de vida por sesión', async () => {
        await signUpAndSignIn();
        const session = records.session[0] as { createdAt: Date; expiresAt: Date };
        const lifetimeMs = new Date(session.expiresAt).getTime() - new Date(session.createdAt).getTime();
        const sixDays = 6 * 24 * 60 * 60 * 1000;
        const eightDays = 8 * 24 * 60 * 60 * 1000;
        expect(lifetimeMs).toBeGreaterThan(sixDays);
        expect(lifetimeMs).toBeLessThan(eightDays);
    });

    it('una sesión caducada no autentica aunque la cookie sea íntegra', async () => {
        const { cookie } = await signUpAndSignIn();
        expect((await getSession(cookie)).body.user).toBeTruthy();

        records.session[0].expiresAt = new Date(Date.now() - 60_000);

        expectNoSession(await getSession(cookie), 'sesión caducada');
    });

    it('un token de sesión manipulado (firma inválida) no autentica', async () => {
        const { cookie } = await signUpAndSignIn();
        const [name, value] = cookie.split('=');
        const tampered = `${name}=${value.slice(0, -4)}zzzz`;
        expectNoSession(await getSession(tampered), 'token manipulado');
    });
});

describe('aislamiento del paso previo al 2FA', () => {
    it('con 2FA activo el sign-in NO suelta cookie de sesión antes del TOTP', async () => {
        const { cookie } = await signUpAndSignIn();
        const enable = await post('/two-factor/enable', { password: input.password }, cookie);
        expect(enable.status).toBe(200);
        // Activa el TOTP de verdad (enable solo lo deja preparado): genera un
        // código válido desde el secreto del otpauth:// y verifícalo.
        const { totpURI } = await enable.json();
        const secretB32 = new URL(totpURI).searchParams.get('secret') ?? '';
        const { base32 } = await import('@better-auth/utils/base32');
        const { createOTP } = await import('@better-auth/utils/otp');
        const code = await createOTP(base32.decode(secretB32), { digits: 6, period: 30 }).totp();
        const verify = await post('/two-factor/verify-totp', { code }, cookie);
        expect(verify.status).toBe(200);

        const login = await post('/sign-in/email', { email: input.email, password: input.password });
        expect(login.status).toBe(200);
        const body = await login.json();
        expect(body.twoFactorRedirect).toBe(true);

        const setCookie = login.headers.get('set-cookie') ?? '';
        // La cookie de sesión real no puede llegar al navegador en este paso
        // (contrato del orden de plugins, ver lib/better-auth/auth.ts): solo se
        // permite el borrado (session_token=; Max-Age=0), nunca un token vivo.
        expect(setCookie).not.toMatch(/session_token=[^;,\s]{10,}/);
        expect(setCookie).toContain('two_factor=');
        // La cookie temporal del desafío tampoco abre sesión por sí sola.
        const challenge = setCookie.match(/better-auth\.two_factor=[^;]+/);
        expect(challenge).toBeTruthy();
        expectNoSession(await getSession(challenge?.[0] ?? ''), 'cookie del desafío 2FA');
    });
});
