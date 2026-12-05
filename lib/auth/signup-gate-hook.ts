import { createHash } from 'node:crypto';

import { hashIp } from '@/lib/access-request-ip';
import {
    evaluateSignup,
    gateRejectMessage,
    isDisposableEmail,
    resolveGateConfig,
    verifyFormToken,
    type FormTokenVerdict,
    type GateDecision,
    type GateInputs,
} from '@/lib/auth/signup-gate';
import { LOCALE_COOKIE, parseLocale, type Locale } from '@/lib/i18n/locale';

type Env = Record<string, string | undefined>;

export type GateDeps = {
    readSwitchMode: () => Promise<GateInputs['switchMode']>;
    mailboxAlreadyUsed: (email: unknown) => Promise<boolean>;
    incrementCounter: (key: string, ttlMs: number) => Promise<number>;
    /** Devuelve una reserva de cupo (nunca baja de 0). Mejor esfuerzo. */
    releaseCounter: (key: string) => Promise<void>;
    consumeFormToken: (token: string, ttlMs: number) => Promise<boolean>;
    recordAttempt: (args: {
        ipHash: string;
        email: unknown;
        outcome: 'rejected' | 'pending' | 'approved';
        reason: string;
    }) => Promise<string | null>;
};

/** Campos extra que el formulario manda junto al alta (nombres fijos del contrato). */
export const GATE_HONEYPOT_FIELD = 'website';
export const GATE_TOKEN_FIELD = 'formToken';

/** Tope de espera de la BD de la puerta: un Mongo lento nunca bloquea el alta (queda pending). */
export const GATE_IO_TIMEOUT_MS = 1500;
const HOUR_MS = 60 * 60 * 1000;

function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('gate_timeout')), ms);
    });
    return Promise.race([work, timeout]).finally(() => clearTimeout(timer));
}

/**
 * IP del cliente para los limites. Solo se fia del ULTIMO valor de
 * `x-forwarded-for` (lo anade/reemplaza el proxy mas cercano: Caddy en la VM,
 * Vercel en su plataforma). `x-real-ip` NO se usa: detras de Caddy
 * (infra/caddy/Caddyfile, reverse_proxy sin reescribirla) la fija el cliente.
 * Sin XFF devuelve null y la puerta deja la cuenta pending.
 */
export function gateClientIp(headers: Headers | undefined): string | null {
    const parts = (headers?.get('x-forwarded-for') ?? '').split(',').map((p) => p.trim()).filter(Boolean);
    return parts[parts.length - 1] ?? null;
}

export type GateResult = { decision: GateDecision; attemptId: string | null };

/** Idioma de la interfaz (cookie de Ajustes) para el copy de rechazo; sin cookie, espanol. */
function gateLocale(headers: Headers | undefined): Locale {
    const pair = (headers?.get('cookie') ?? '').split(';').map((p) => p.trim())
        .find((p) => p.startsWith(`${LOCALE_COOKIE}=`));
    return parseLocale(pair ? pair.slice(LOCALE_COOKIE.length + 1) : null);
}

/** Traduce el copy de un rechazo; cualquier otra decision pasa intacta. */
function withLocaleMessage(decision: GateDecision, locale: Locale): GateDecision {
    return decision.action === 'reject' ? { ...decision, message: gateRejectMessage(decision.code, locale) } : decision;
}

/**
 * Decide un alta y deja constancia. Nunca lanza: cualquier fallo interno =
 * pending (fail-closed). Con la puerta apagada no hace NADA (ni lecturas ni
 * escrituras): el alta se comporta como antes de esta funcion.
 */
export async function decideSignup(args: {
    body: unknown;
    headers: Headers | undefined;
    env: Env;
    deps: GateDeps;
    nowMs?: number;
    ioTimeoutMs?: number;
}): Promise<GateResult> {
    const { body, headers, env, deps } = args;
    const config = resolveGateConfig(env);
    const locale = gateLocale(headers);
    if (!config.enabled) return { decision: { action: 'pending', reason: 'disabled' }, attemptId: null };
    const nowMs = args.nowMs ?? Date.now();
    const limit = args.ioTimeoutMs ?? GATE_IO_TIMEOUT_MS;
    const fields = (body && typeof body === 'object' ? body : {}) as Record<string, unknown>;
    const email = fields.email;
    const secret = env.BETTER_AUTH_SECRET;
    const ip = gateClientIp(headers);
    const ipHash = hashIp(ip ?? 'unknown', secret ?? '');
    const bucket = Math.floor(nowMs / HOUR_MS);
    const record = (decision: GateDecision) => withTimeout(
        deps.recordAttempt({
            ipHash,
            email,
            outcome: decision.action === 'reject' ? 'rejected' : decision.action === 'approve' ? 'approved' : 'pending',
            reason: decision.reason,
        }),
        limit,
    ).catch(() => null);
    try {
        const honeypot = fields[GATE_HONEYPOT_FIELD];
        const hard = evaluateSignup({
            config, email, honeypot, formToken: 'missing', switchMode: null, counters: null,
        });
        if (hard.action === 'reject' && (hard.reason === 'honeypot' || isDisposableEmail(email))) {
            const decision = withLocaleMessage(hard, locale);
            return { decision, attemptId: await record(decision) };
        }
        if (ip === null) {
            const decision: GateDecision = { action: 'pending', reason: 'ip_unknown' };
            return { decision, attemptId: await record(decision) };
        }
        const read = async () => {
            const ipAttemptsThisHour = await deps.incrementCounter(`ip:${ipHash}:${bucket}`, 2 * HOUR_MS);
            const [switchMode, mailboxUsed] = await Promise.all([deps.readSwitchMode(), deps.mailboxAlreadyUsed(email)]);
            return { ipAttemptsThisHour, switchMode, mailboxUsed };
        };
        const { ipAttemptsThisHour, switchMode, mailboxUsed } = await withTimeout(read(), limit);
        let formToken: FormTokenVerdict = verifyFormToken(fields[GATE_TOKEN_FIELD], secret, config, nowMs);
        if (formToken === 'ok') {
            const first = await withTimeout(deps.consumeFormToken(String(fields[GATE_TOKEN_FIELD]), config.maxFormAgeMs), limit);
            if (!first) formToken = 'used';
        }
        const inputs = (approvedThisHour: number): GateInputs => ({
            config,
            email,
            honeypot,
            formToken,
            switchMode,
            counters: { ipAttemptsThisHour, approvedThisHour, mailboxAlreadyUsed: mailboxUsed },
        });
        let decision = evaluateSignup(inputs(0));
        const globalKey = `approved:${bucket}`;
        let reserved = false;
        if (decision.action === 'approve') {
            // Cupo por IP primero: una IP no puede quedarse con el cupo global (DoS del cap).
            const ipApprovals = await withTimeout(deps.incrementCounter(`ipok:${ipHash}:${bucket}`, 2 * HOUR_MS), limit);
            if (ipApprovals > config.maxApprovedPerIpPerHour) {
                decision = { action: 'pending', reason: 'ip_approval_cap' };
            } else {
                // Reserva atomica del cupo global: el contador devuelve el numero de ESTA alta.
                reserved = true;
                const approvedThisHour = await withTimeout(deps.incrementCounter(globalKey, 2 * HOUR_MS), limit);
                decision = evaluateSignup(inputs(approvedThisHour));
            }
        }
        const attemptId = await record(decision);
        // Aprobar sin dejar constancia (auditoria) no es aceptable: fail-closed. Y el cupo
        // reservado se devuelve: un intento que acaba pending no puede consumir el cap.
        if (decision.action === 'approve' && attemptId === null) {
            await deps.releaseCounter(globalKey).catch(() => undefined);
            return { decision: { action: 'pending', reason: 'record_failed' }, attemptId: null };
        }
        if (reserved && decision.action !== 'approve') {
            await deps.releaseCounter(globalKey).catch(() => undefined);
        }
        return { decision: withLocaleMessage(decision, locale), attemptId };
    } catch {
        return { decision: { action: 'pending', reason: 'gate_error' }, attemptId: null };
    }
}

/** Intentos pendientes entre `create.before` y `create.after` de la misma alta (acotado y con caducidad). */
const GATE_MEMORY_MAX = 500;
const GATE_MEMORY_TTL_MS = 2 * 60 * 1000;
const gateMemory = new Map<string, { attemptId: string | null; approved: boolean; at: number }>();

export function rememberGate(email: string, value: { attemptId: string | null; approved: boolean }, now: number = Date.now()): void {
    for (const [key, entry] of gateMemory) {
        if (now - entry.at > GATE_MEMORY_TTL_MS) gateMemory.delete(key);
    }
    while (gateMemory.size >= GATE_MEMORY_MAX) {
        const oldest = gateMemory.keys().next().value;
        if (oldest === undefined) break;
        gateMemory.delete(oldest);
    }
    gateMemory.set(email, { ...value, at: now });
}

export function takeGate(email: string): { attemptId: string | null; approved: boolean } | null {
    const entry = gateMemory.get(email);
    gateMemory.delete(email);
    return entry ? { attemptId: entry.attemptId, approved: entry.approved } : null;
}

export function gateMemorySize(): number {
    return gateMemory.size;
}

/** Tras crear la cuenta: enlaza el intento y, si fue autoaprobada, auditoria + aviso al usuario. Devuelve true si fue autoaprobada. */
export async function finishGate(args: {
    user: { id: string; email?: string | null; name?: string | null };
    attachUser: (attemptId: string | null, userId: string) => Promise<void>;
    notifyApproved: (a: { email: string; name?: string | null }) => Promise<boolean>;
    createApproval: (a: { userId: string; email: string; name: string; userNotified: boolean }) => Promise<unknown>;
}): Promise<boolean> {
    const email = (args.user.email ?? '').trim().toLowerCase();
    const gate = takeGate(email);
    if (!gate) return false;
    await args.attachUser(gate.attemptId, args.user.id);
    if (!gate.approved) return false;
    const notified = await args.notifyApproved({ email, name: args.user.name });
    await args.createApproval({ userId: args.user.id, email, name: args.user.name ?? '', userNotified: notified });
    return true;
}

export function hashToken(token: string): string {
    return createHash('sha256').update(token).digest('hex');
}
