import { describe, expect, it, vi } from 'vitest';

import {
    createFormToken,
    emailMailboxKey,
    evaluateSignup,
    isDisposableEmail,
    resolveGateConfig,
    verifyFormToken,
    type GateInputs,
} from '@/lib/auth/signup-gate';
import { decideSignup, type GateDeps } from '@/lib/auth/signup-gate-hook';

const SECRET = 'synthetic-secret-for-tests-0123456789abcdef';
const config = resolveGateConfig({ ALLOW_AUTO_APPROVE: 'true' });
const good: GateInputs = {
    config,
    email: 'ana@example.com',
    honeypot: '',
    formToken: 'ok',
    switchMode: 'auto',
    counters: { ipAttemptsLastHour: 0, approvedLastHour: 0, mailboxAlreadyUsed: false },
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
        const at = (n: number) => evaluateSignup({ ...good, counters: { ...good.counters!, approvedLastHour: n } });
        expect(at(9).action).toBe('approve');
        expect(at(10)).toEqual({ action: 'pending', reason: 'hourly_cap' });
    });
    it('rechaza honeypot relleno, desechables, IP excedida y buzon repetido', () => {
        expect(evaluateSignup({ ...good, honeypot: 'http://spam' })).toMatchObject({ action: 'reject', status: 400, reason: 'honeypot' });
        expect(evaluateSignup({ ...good, email: 'x@mailinator.com' })).toMatchObject({ action: 'reject', status: 403, reason: 'disposable' });
        const ip = (n: number) => evaluateSignup({ ...good, counters: { ...good.counters!, ipAttemptsLastHour: n } });
        expect(ip(4).action).toBe('approve');
        expect(ip(5)).toMatchObject({ action: 'reject', status: 429, reason: 'ip_rate' });
        expect(evaluateSignup({ ...good, counters: { ...good.counters!, mailboxAlreadyUsed: true } }))
            .toMatchObject({ action: 'reject', status: 403, reason: 'mailbox_duplicate' });
    });
    it('los rechazos duros valen aunque la autoaprobacion este apagada', () => {
        const off = { ...good, config: resolveGateConfig({}) };
        expect(evaluateSignup({ ...off, email: 'x@yopmail.com' }).action).toBe('reject');
        expect(evaluateSignup({ ...off, honeypot: 'x' }).action).toBe('reject');
    });
});

describe('decideSignup (orquestacion)', () => {
    const env = { ALLOW_AUTO_APPROVE: 'true', BETTER_AUTH_SECRET: SECRET };
    const now = 1_800_000_000_000;
    const deps = (over: Partial<GateDeps> = {}): GateDeps => ({
        readSwitchMode: async () => 'auto',
        readCounters: async () => ({ ipAttemptsLastHour: 0, approvedLastHour: 0, mailboxAlreadyUsed: false }),
        recordAttempt: vi.fn(async () => 'attempt-1'),
        ...over,
    });
    const body = (extra: Record<string, unknown> = {}) => ({
        email: 'ana@example.com',
        formToken: createFormToken({ secret: SECRET, nowMs: now - 10_000 }),
        ...extra,
    });
    const headers = new Headers({ 'x-real-ip': '203.0.113.9' });

    it('autoaprueba y registra el intento sin guardar la IP en claro', async () => {
        const d = deps();
        const out = await decideSignup({ body: body(), headers, env, deps: d, nowMs: now });
        expect(out.decision).toEqual({ action: 'approve', reason: 'auto' });
        expect(out.attemptId).toBe('attempt-1');
        const call = (d.recordAttempt as ReturnType<typeof vi.fn>).mock.calls[0][0];
        expect(call.outcome).toBe('approved');
        expect(JSON.stringify(call)).not.toContain('203.0.113.9');
    });
    it('sin token (llamada directa a la API) queda pending, no rechazada', async () => {
        const out = await decideSignup({ body: { email: 'ana@example.com' }, headers, env, deps: deps(), nowMs: now });
        expect(out.decision).toEqual({ action: 'pending', reason: 'form_missing' });
    });
    it('un fallo de la base de datos deja pending, nunca aprobada', async () => {
        const boom = deps({ readSwitchMode: async () => { throw new Error('mongo caido'); } });
        const out = await decideSignup({ body: body(), headers, env, deps: boom, nowMs: now });
        expect(out.decision).toEqual({ action: 'pending', reason: 'gate_error' });
        const noCounters = deps({ readCounters: async () => null });
        expect((await decideSignup({ body: body(), headers, env, deps: noCounters, nowMs: now })).decision.action).toBe('pending');
    });
    it('un cuerpo que no es objeto no rompe y no se aprueba', async () => {
        const out = await decideSignup({ body: null, headers: undefined, env, deps: deps(), nowMs: now });
        expect(out.decision.action).toBe('pending');
    });
    it('el honeypot rechaza y deja constancia como rejected', async () => {
        const d = deps();
        const out = await decideSignup({ body: body({ website: 'x' }), headers, env, deps: d, nowMs: now });
        expect(out.decision).toMatchObject({ action: 'reject', reason: 'honeypot' });
        expect((d.recordAttempt as ReturnType<typeof vi.fn>).mock.calls[0][0].outcome).toBe('rejected');
    });
    it('una BD colgada no bloquea el alta: pending por tiempo agotado', async () => {
        const hung = deps({ readSwitchMode: () => new Promise(() => {}) });
        const out = await decideSignup({ body: body(), headers, env, deps: hung, nowMs: now, ioTimeoutMs: 20 });
        expect(out.decision).toEqual({ action: 'pending', reason: 'gate_error' });
    });
    it('un registro del intento colgado no cambia la decision', async () => {
        const slowRecord = deps({ recordAttempt: () => new Promise(() => {}) });
        const out = await decideSignup({ body: body(), headers, env, deps: slowRecord, nowMs: now, ioTimeoutMs: 20 });
        expect(out.decision.action).toBe('approve');
        expect(out.attemptId).toBeNull();
    });
});
