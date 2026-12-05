import { describe, expect, it, vi } from 'vitest';

import {
    createFormToken,
    emailMailboxKey,
    evaluateSignup,
    gateRejectMessage,
    isDisposableEmail,
    resolveGateConfig,
    verifyFormToken,
    type GateInputs,
} from '@/lib/auth/signup-gate';
import {
    createGateAdminToken, verifyGateAdminToken,
} from '@/lib/auth/signup-gate';
import {
    decideSignup, finishGate, gateClientIp, gateMemorySize, rememberGate, takeGate, type GateDeps,
} from '@/lib/auth/signup-gate-hook';

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';
const config = resolveGateConfig({ ALLOW_AUTO_APPROVE: 'true' });
const good: GateInputs = {
    config,
    email: 'ana@example.com',
    honeypot: '',
    formToken: 'ok',
    switchMode: 'auto',
    counters: { ipAttemptsThisHour: 1, approvedThisHour: 1, mailboxAlreadyUsed: false },
};

describe('resolveGateConfig', () => {
    it('esta apagada por defecto y solo se activa con ALLOW_AUTO_APPROVE=true', () => {
        expect(resolveGateConfig({}).enabled).toBe(false);
        expect(resolveGateConfig({ ALLOW_AUTO_APPROVE: '1' }).enabled).toBe(false);
        expect(resolveGateConfig({ ALLOW_AUTO_APPROVE: 'true' }).enabled).toBe(true);
    });
    it('usa 10 por hora, 5 por IP, 3 s y rechaza valores absurdos', () => {
        const c = resolveGateConfig({ AUTO_APPROVE_MAX_PER_HOUR: '-4', SIGNUP_MAX_PER_IP_PER_HOUR: 'x', SIGNUP_MIN_FORM_AGE_MS: '0' });
        expect([c.maxPerHour, c.maxPerIpPerHour, c.minFormAgeMs]).toEqual([10, 5, 3000]);
        expect(resolveGateConfig({ AUTO_APPROVE_MAX_PER_HOUR: '25' }).maxPerHour).toBe(25);
    });
});

describe('emailMailboxKey', () => {
    it('quita alias +tag y puntos/dominio de Gmail', () => {
        expect(emailMailboxKey('A.n.a+x@GoogleMail.com')).toBe('ana@gmail.com');
        expect(emailMailboxKey('ana+promo@empresa.es')).toBe('ana@empresa.es');
        expect(emailMailboxKey('a.na@empresa.es')).toBe('a.na@empresa.es');
    });
    it('devuelve vacio si no es un email', () => {
        expect(emailMailboxKey('sin-arroba')).toBe('');
        expect(emailMailboxKey('+solo@x.es')).toBe('');
        expect(emailMailboxKey(7)).toBe('');
    });
});

describe('isDisposableEmail', () => {
    it('detecta dominio y subdominios de desechables', () => {
        expect(isDisposableEmail('x@mailinator.com')).toBe(true);
        expect(isDisposableEmail('x@sub.yopmail.com')).toBe(true);
        expect(isDisposableEmail('X@MAILINATOR.COM')).toBe(true);
    });
    it('no marca dominios normales ni parecidos', () => {
        expect(isDisposableEmail('x@gmail.com')).toBe(false);
        expect(isDisposableEmail('x@notmailinator.com')).toBe(false);
        expect(isDisposableEmail('x@mailinator.com.es')).toBe(false);
        expect(isDisposableEmail('roto')).toBe(false);
    });
});

describe('form token', () => {
    const cfg = { minFormAgeMs: 3000, maxFormAgeMs: 7_200_000 };
    const t0 = 1_800_000_000_000;
    const token = createFormToken({ secret: SECRET, nowMs: t0 });
    it('acepta un token con edad humana', () => {
        expect(verifyFormToken(token, SECRET, cfg, t0 + 5000)).toBe('ok');
        expect(verifyFormToken(token, SECRET, cfg, t0 + 3000)).toBe('ok');
    });
    it('distingue demasiado rapido, caducado, ausente e invalido', () => {
        expect(verifyFormToken(token, SECRET, cfg, t0 + 2999)).toBe('too_fast');
        expect(verifyFormToken(token, SECRET, cfg, t0 + 7_200_001)).toBe('expired');
        expect(verifyFormToken(undefined, SECRET, cfg, t0)).toBe('missing');
        expect(verifyFormToken('', SECRET, cfg, t0)).toBe('missing');
        expect(verifyFormToken('1800000000000.firma', SECRET, cfg, t0 + 5000)).toBe('invalid');
        expect(verifyFormToken(token, 'otro-secreto', cfg, t0 + 5000)).toBe('invalid');
        expect(verifyFormToken(token, undefined, cfg, t0 + 5000)).toBe('invalid');
        // Cambiar la hora invalida la firma (no se puede envejecer un token a mano).
        const forged = `${t0 - 10_000_000}.${token.split('.')[1]}`;
        expect(verifyFormToken(forged, SECRET, cfg, t0 + 5000)).toBe('invalid');
    });
});

describe('evaluateSignup', () => {
    it('autoaprueba cuando todo pasa', () => {
        expect(evaluateSignup(good)).toEqual({ action: 'approve', reason: 'auto' });
    });
    it('sin ALLOW_AUTO_APPROVE queda pending', () => {
        expect(evaluateSignup({ ...good, config: resolveGateConfig({}) })).toEqual({ action: 'pending', reason: 'disabled' });
    });
    it('kill switch en pending y lectura fallida dejan pending', () => {
        expect(evaluateSignup({ ...good, switchMode: 'pending' })).toEqual({ action: 'pending', reason: 'kill_switch' });
        expect(evaluateSignup({ ...good, switchMode: null })).toEqual({ action: 'pending', reason: 'switch_unreadable' });
        expect(evaluateSignup({ ...good, counters: null })).toEqual({ action: 'pending', reason: 'counters_unreadable' });
    });
    it('token ausente, rapido o caducado deja pending', () => {
        for (const formToken of ['missing', 'invalid', 'too_fast', 'expired'] as const) {
            expect(evaluateSignup({ ...good, formToken })).toEqual({ action: 'pending', reason: `form_${formToken}` });
        }
    });
    it('el tope por hora manda a cola justo en el limite', () => {
        const at = (n: number) => evaluateSignup({ ...good, counters: { ...good.counters!, approvedThisHour: n } });
        expect(at(10).action).toBe('approve');
        expect(at(11)).toEqual({ action: 'pending', reason: 'hourly_cap' });
    });
    it('rechaza honeypot relleno, desechables, IP excedida y buzon repetido', () => {
        expect(evaluateSignup({ ...good, honeypot: 'http://spam' })).toMatchObject({ action: 'reject', status: 400, reason: 'honeypot' });
        expect(evaluateSignup({ ...good, email: 'x@mailinator.com' })).toMatchObject({ action: 'reject', status: 403, reason: 'disposable' });
        const ip = (n: number) => evaluateSignup({ ...good, counters: { ...good.counters!, ipAttemptsThisHour: n } });
        expect(ip(5).action).toBe('approve');
        expect(ip(6)).toMatchObject({ action: 'reject', status: 429, reason: 'ip_rate' });
        expect(evaluateSignup({ ...good, counters: { ...good.counters!, mailboxAlreadyUsed: true } }))
            .toMatchObject({ action: 'reject', status: 403, reason: 'mailbox_duplicate' });
    });
    it('apagada es neutra: ni siquiera los rechazos duros cambian el alta actual', () => {
        const off = { ...good, config: resolveGateConfig({}) };
        expect(evaluateSignup({ ...off, email: 'x@yopmail.com' })).toEqual({ action: 'pending', reason: 'disabled' });
        expect(evaluateSignup({ ...off, honeypot: 'x' })).toEqual({ action: 'pending', reason: 'disabled' });
    });
    it('un dominio desechable con punto final tambien se detecta', () => {
        expect(isDisposableEmail('x@mailinator.com.')).toBe(true);
        expect(emailMailboxKey('Ana@Empresa.es.')).toBe('ana@empresa.es');
    });
    it('un token ya usado deja pending', () => {
        expect(evaluateSignup({ ...good, formToken: 'used' })).toEqual({ action: 'pending', reason: 'form_used' });
    });
});


/** Fake con contadores y tokens atomicos, como Mongo ($inc devuelve el valor ya incrementado; unique en tokens). */
function fakeDeps(over: Partial<GateDeps> = {}): GateDeps & { counters: Map<string, number>; used: Set<string>; recorded: unknown[] } {
    const counters = new Map<string, number>();
    const used = new Set<string>();
    const recorded: unknown[] = [];
    return {
        counters, used, recorded,
        readSwitchMode: async () => 'auto',
        mailboxAlreadyUsed: async () => false,
        incrementCounter: async (key) => { const n = (counters.get(key) ?? 0) + 1; counters.set(key, n); return n; },
        releaseCounter: async (key) => { const n = counters.get(key) ?? 0; if (n > 0) counters.set(key, n - 1); },
        consumeFormToken: async (token) => { if (used.has(token)) return false; used.add(token); return true; },
        recordAttempt: async (a) => { recorded.push(a); return `attempt-${recorded.length}`; },
        ...over,
    };
}

describe('gateRejectMessage', () => {
    it('traduce los tres codigos y cae al generico con un codigo desconocido', () => {
        expect(gateRejectMessage('SIGNUP_BLOCKED', 'en')).toBe('We could not create the account. Try again in a few minutes.');
        expect(gateRejectMessage('SIGNUP_RATE_LIMITED', 'en')).toContain('Too many sign-up attempts');
        expect(gateRejectMessage('SIGNUP_EMAIL_NOT_ALLOWED', 'en')).toContain('temporary addresses are not allowed');
        expect(gateRejectMessage('SIGNUP_RATE_LIMITED', 'es')).toBe('Demasiados intentos de alta desde tu conexion. Prueba de nuevo mas tarde.');
        expect(gateRejectMessage('CODIGO_INVENTADO', 'en')).toBe(gateRejectMessage('SIGNUP_BLOCKED', 'en'));
        expect(gateRejectMessage('SIGNUP_BLOCKED')).toBe(gateRejectMessage('SIGNUP_BLOCKED', 'es'));
    });
});

describe('decideSignup (orquestacion)', () => {
    const env = { ALLOW_AUTO_APPROVE: 'true', BETTER_AUTH_SECRET: SECRET };
    const now = 1_800_000_000_000;
    const tokenAt = (ms = 10_000) => createFormToken({ secret: SECRET, nowMs: now - ms });
    const body = (extra: Record<string, unknown> = {}) => ({ email: 'ana@example.com', formToken: tokenAt(), ...extra });
    const headers = (ip = '203.0.113.9') => new Headers({ 'x-forwarded-for': `198.51.100.1, ${ip}` });
    const run = (b: unknown, deps: GateDeps, over: Record<string, unknown> = {}) =>
        decideSignup({ body: b, headers: headers(), env, deps, nowMs: now, ...over });

    it('apagada no hace nada: ni lecturas ni escrituras ni rechazos', async () => {
        const d = fakeDeps();
        const spies = Object.fromEntries(['readSwitchMode', 'mailboxAlreadyUsed', 'incrementCounter', 'releaseCounter', 'consumeFormToken', 'recordAttempt']
            .map((k) => [k, vi.fn(async () => { throw new Error('no debe llamarse'); })])) as unknown as GateDeps;
        const out = await decideSignup({ body: body({ website: 'x', email: 'x@mailinator.com' }), headers: headers(), env: { BETTER_AUTH_SECRET: SECRET }, deps: { ...d, ...spies }, nowMs: now });
        expect(out).toEqual({ decision: { action: 'pending', reason: 'disabled' }, attemptId: null });
        for (const fn of Object.values(spies)) expect(fn).not.toHaveBeenCalled();
    });
    it('autoaprueba y registra el intento sin guardar la IP en claro', async () => {
        const d = fakeDeps();
        const out = await run(body(), d);
        expect(out.decision).toEqual({ action: 'approve', reason: 'auto' });
        expect(out.attemptId).toBe('attempt-1');
        expect(JSON.stringify(d.recorded)).not.toContain('203.0.113.9');
    });
    it('la IP sale del ultimo x-forwarded-for y x-real-ip no cuenta', async () => {
        expect(gateClientIp(new Headers({ 'x-forwarded-for': '1.1.1.1, 2.2.2.2' }))).toBe('2.2.2.2');
        expect(gateClientIp(new Headers({ 'x-real-ip': '9.9.9.9' }))).toBeNull();
        const d = fakeDeps();
        const out = await decideSignup({ body: body(), headers: new Headers({ 'x-real-ip': '9.9.9.9' }), env, deps: d, nowMs: now });
        expect(out.decision).toEqual({ action: 'pending', reason: 'ip_unknown' });
    });
    it('el token es de un solo uso: la repeticion queda pending', async () => {
        const d = fakeDeps();
        const b = body();
        expect((await run(b, d)).decision.action).toBe('approve');
        expect((await run(b, d)).decision).toEqual({ action: 'pending', reason: 'form_used' });
    });
    it('sin token (llamada directa a la API) queda pending, no rechazada', async () => {
        expect((await run({ email: 'ana@example.com' }, fakeDeps())).decision).toEqual({ action: 'pending', reason: 'form_missing' });
    });
    it('30 altas en paralelo: nunca mas de 5 por IP ni 10 globales', async () => {
        const d = fakeDeps();
        const results = await Promise.all(Array.from({ length: 30 }, (_, i) => decideSignup({
            body: { email: `u${i}@example.com`, formToken: createFormToken({ secret: SECRET, nowMs: now - 10_000 - i }) },
            headers: headers(`203.0.113.${i % 6}`), // 6 IPs x 5 altas
            env, deps: d, nowMs: now,
        })));
        const approved = results.filter((r) => r.decision.action === 'approve').length;
        const perIp = new Map<string, number>();
        results.forEach((r, i) => { if (r.decision.action === 'approve') perIp.set(String(i % 6), (perIp.get(String(i % 6)) ?? 0) + 1); });
        expect(approved).toBe(10);
        expect(Math.max(...perIp.values())).toBeLessThanOrEqual(2);
        expect(results.filter((r) => r.decision.action === 'pending' && r.decision.reason === 'hourly_cap' || r.decision.action === 'pending' && r.decision.reason === 'ip_approval_cap')).toHaveLength(20);
    });
    it('una sola IP con 30 altas en paralelo: 5 pasan el limite (2 aprobadas, 3 pending), el resto 429', async () => {
        const d = fakeDeps();
        const results = await Promise.all(Array.from({ length: 30 }, (_, i) => decideSignup({
            body: { email: `v${i}@example.com`, formToken: createFormToken({ secret: SECRET, nowMs: now - 10_000 - i }) },
            headers: headers(), env, deps: d, nowMs: now,
        })));
        expect(results.filter((r) => r.decision.action === 'approve')).toHaveLength(2);
        expect(results.filter((r) => r.decision.action === 'pending' && r.decision.reason === 'ip_approval_cap')).toHaveLength(3);
        expect(results.filter((r) => r.decision.action === 'reject')).toHaveLength(25);
    });
    it('approve con recordAttempt fallido o lento queda pending (fail-closed)', async () => {
        const failed = fakeDeps({ recordAttempt: async () => null });
        expect((await run(body(), failed)).decision).toEqual({ action: 'pending', reason: 'record_failed' });
        const hung = fakeDeps({ recordAttempt: () => new Promise(() => {}) });
        expect((await run(body(), hung, { ioTimeoutMs: 20 })).decision).toEqual({ action: 'pending', reason: 'record_failed' });
    });
    it('DoS del cap: una IP no puede quedarse con el cupo global; otras IPs siguen aprobando', async () => {
        const d = fakeDeps();
        const attacker = Array.from({ length: 5 }, (_, i) => decideSignup({
            body: { email: `a${i}@example.com`, formToken: createFormToken({ secret: SECRET, nowMs: now - 10_000 - i }) },
            headers: headers('203.0.113.50'), env, deps: d, nowMs: now,
        }));
        await Promise.all(attacker);
        expect(d.counters.get(`approved:${Math.floor(now / 3_600_000)}`)).toBe(2);
        const legit = await decideSignup({ body: body({ email: 'legit@example.com', formToken: tokenAt(20_000) }), headers: headers('198.51.100.77'), env, deps: d, nowMs: now });
        expect(legit.decision).toEqual({ action: 'approve', reason: 'auto' });
    });
    it('record_failed devuelve el cupo global reservado', async () => {
        const d = fakeDeps({ recordAttempt: async () => null });
        const out = await run(body(), d);
        expect(out.decision).toEqual({ action: 'pending', reason: 'record_failed' });
        expect(d.counters.get(`approved:${Math.floor(now / 3_600_000)}`)).toBe(0);
    });
    it('un fallo al devolver el cupo no rompe ni aprueba', async () => {
        const d = fakeDeps({ recordAttempt: async () => null, releaseCounter: async () => { throw new Error('mongo'); } });
        expect((await run(body(), d)).decision).toEqual({ action: 'pending', reason: 'record_failed' });
    });
    it('hourly_cap devuelve la reserva para que el contador no crezca por encima del tope', async () => {
        const d = fakeDeps();
        const bucketKey = `approved:${Math.floor(now / 3_600_000)}`;
        d.counters.set(bucketKey, 10);
        const out = await run(body(), d);
        expect(out.decision).toEqual({ action: 'pending', reason: 'hourly_cap' });
        expect(d.counters.get(bucketKey)).toBe(10);
    });
    it('fallo al devolver la reserva en hourly_cap conserva el motivo', async () => {
        const d = fakeDeps({ releaseCounter: async () => { throw new Error('mongo'); } });
        d.counters.set(`approved:${Math.floor(now / 3_600_000)}`, 10);
        expect((await run(body(), d)).decision).toEqual({ action: 'pending', reason: 'hourly_cap' });
    });
    it('un fallo o cuelgue de la base de datos deja pending, nunca aprobada', async () => {
        const boom = fakeDeps({ readSwitchMode: async () => { throw new Error('mongo caido'); } });
        expect((await run(body(), boom)).decision).toEqual({ action: 'pending', reason: 'gate_error' });
        const hung = fakeDeps({ incrementCounter: () => new Promise(() => {}) });
        expect((await run(body(), hung, { ioTimeoutMs: 20 })).decision).toEqual({ action: 'pending', reason: 'gate_error' });
    });
    it('un cuerpo que no es objeto no rompe y no se aprueba', async () => {
        expect((await run(null, fakeDeps())).decision.action).toBe('pending');
    });
    it('honeypot y desechables rechazan sin tocar contadores', async () => {
        const d = fakeDeps();
        expect((await run(body({ website: 'x' }), d)).decision).toMatchObject({ action: 'reject', reason: 'honeypot' });
        expect((await run(body({ email: 'x@mailinator.com.' }), d)).decision).toMatchObject({ action: 'reject', reason: 'disposable' });
        expect(d.counters.size).toBe(0);
    });
    it('el copy de rechazo sale en el idioma de la cookie (y en espanol sin ella)', async () => {
        const en = (b: unknown) => decideSignup({
            body: b, headers: new Headers({ 'x-forwarded-for': '203.0.113.9', cookie: 'gerarai_locale=en' }),
            env, deps: fakeDeps(), nowMs: now,
        });
        // Rechazo duro (antes de contadores) y rechazo por limite (tras contadores).
        expect((await en(body({ website: 'x' }))).decision).toMatchObject({
            action: 'reject', message: 'We could not create the account. Try again in a few minutes.',
        });
        expect((await en(body({ email: 'x@mailinator.com' }))).decision).toMatchObject({
            action: 'reject', message: 'Use a personal or work email: temporary addresses are not allowed.',
        });
        // Sin cookie (o con valor invalido): el espanol de siempre, byte a byte.
        expect((await run(body({ website: 'x' }), fakeDeps())).decision).toMatchObject({
            action: 'reject', message: 'No hemos podido crear la cuenta. Prueba de nuevo en unos minutos.',
        });
        const weird = await decideSignup({
            body: body({ website: 'x' }), headers: new Headers({ 'x-forwarded-for': '203.0.113.9', cookie: 'otra=1; gerarai_locale=fr-FR' }),
            env, deps: fakeDeps(), nowMs: now,
        });
        expect(weird.decision).toMatchObject({ action: 'reject', message: 'No hemos podido crear la cuenta. Prueba de nuevo en unos minutos.' });
        // Una decision no-rechazo no lleva copy aunque haya cookie.
        expect((await en(body())).decision).toEqual({ action: 'approve', reason: 'auto' });
        // Rechazo por limite de IP (camino final, tras contadores), tambien traducido.
        const d = fakeDeps();
        let last;
        for (let i = 0; i < 7; i++) {
            last = await decideSignup({
                body: { email: `l${i}@example.com`, formToken: createFormToken({ secret: SECRET, nowMs: now - 10_000 - i }) },
                headers: new Headers({ 'x-forwarded-for': '203.0.113.9', cookie: 'gerarai_locale=en' }),
                env, deps: d, nowMs: now,
            });
        }
        expect(last!.decision).toMatchObject({
            action: 'reject', reason: 'ip_rate',
            message: 'Too many sign-up attempts from your connection. Please try again later.',
        });
    });
    it('kill switch en pending o ilegible nunca aprueba', async () => {
        expect((await run(body(), fakeDeps({ readSwitchMode: async () => 'pending' }))).decision).toEqual({ action: 'pending', reason: 'kill_switch' });
        expect((await run(body(), fakeDeps({ readSwitchMode: async () => null }))).decision).toEqual({ action: 'pending', reason: 'switch_unreadable' });
    });
});

describe('wiring: memoria entre create.before y create.after', () => {
    it('autoaprobada: enlaza el intento, avisa y deja la auditoria', async () => {
        rememberGate('ana@example.com', { attemptId: 'a1', approved: true });
        const attachUser = vi.fn(async () => {});
        const notifyApproved = vi.fn(async () => true);
        const createApproval = vi.fn(async () => ({}));
        const out = await finishGate({ user: { id: 'u1', email: ' ANA@example.com ', name: 'Ana' }, attachUser, notifyApproved, createApproval });
        expect(out).toBe(true);
        expect(attachUser).toHaveBeenCalledWith('a1', 'u1');
        expect(notifyApproved).toHaveBeenCalledWith({ email: 'ana@example.com', name: 'Ana' });
        expect(createApproval).toHaveBeenCalledWith({ userId: 'u1', email: 'ana@example.com', name: 'Ana', userNotified: true });
        expect(takeGate('ana@example.com')).toBeNull();
    });
    it('pending: enlaza el intento pero no avisa ni crea auditoria (sigue el flujo normal)', async () => {
        rememberGate('bea@example.com', { attemptId: 'a2', approved: false });
        const attachUser = vi.fn(async () => {});
        const notifyApproved = vi.fn(async () => true);
        const createApproval = vi.fn(async () => ({}));
        expect(await finishGate({ user: { id: 'u2', email: 'bea@example.com' }, attachUser, notifyApproved, createApproval })).toBe(false);
        expect(attachUser).toHaveBeenCalledWith('a2', 'u2');
        expect(notifyApproved).not.toHaveBeenCalled();
        expect(createApproval).not.toHaveBeenCalled();
    });
    it('sin intento recordado no hace nada', async () => {
        const attachUser = vi.fn(async () => {});
        expect(await finishGate({ user: { id: 'u3', email: 'x@example.com' }, attachUser, notifyApproved: vi.fn(), createApproval: vi.fn() })).toBe(false);
        expect(attachUser).not.toHaveBeenCalled();
    });
    it('el correo falla: la auditoria queda sin userNotified', async () => {
        rememberGate('cai@example.com', { attemptId: 'a3', approved: true });
        const createApproval = vi.fn(async () => ({}));
        await finishGate({ user: { id: 'u4', email: 'cai@example.com' }, attachUser: vi.fn(async () => {}), notifyApproved: async () => false, createApproval });
        expect(createApproval).toHaveBeenCalledWith(expect.objectContaining({ userNotified: false }));
    });
    it('la memoria esta acotada (500) y caduca (2 min)', () => {
        const t0 = 1_000_000;
        for (let i = 0; i < 700; i++) rememberGate(`m${i}@example.com`, { attemptId: String(i), approved: false }, t0);
        expect(gateMemorySize()).toBeLessThanOrEqual(500);
        rememberGate('nuevo@example.com', { attemptId: 'n', approved: false }, t0 + 3 * 60 * 1000);
        expect(gateMemorySize()).toBe(1);
    });
});

describe('token del kill switch', () => {
    it('solo vale el token con alcance propio, vigente y bien firmado', () => {
        const t = createGateAdminToken({ secret: SECRET, nowMs: 1_000_000 });
        expect(verifyGateAdminToken(t, SECRET, 1_000_000 + 1000)).toBe(true);
        expect(verifyGateAdminToken(t, SECRET, 1_000_000 + 25 * 3600 * 1000)).toBe(false);
        expect(verifyGateAdminToken(t, 'otro', 1_000_000)).toBe(false);
        expect(verifyGateAdminToken(`${t}x`, SECRET, 1_000_000)).toBe(false);
        expect(verifyGateAdminToken('admin-list.9999999999.abc', SECRET)).toBe(false);
        expect(verifyGateAdminToken(undefined, SECRET)).toBe(false);
    });
});
