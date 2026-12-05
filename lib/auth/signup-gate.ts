/**
 * Puerta de autoaprobacion de altas: reglas puras (sin red ni base de datos).
 *
 * Modelo (orden de Nico, 2026-12-04): las cuentas nuevas pueden entrar solas
 * si pasan controles baratos; cualquier duda las deja `pending` (como hasta
 * ahora, las aprueba Nico) y solo los abusos claros se rechazan.
 *
 * Fail-closed: autoaprobar exige TODO esto a la vez:
 *   - ALLOW_AUTO_APPROVE=true en el entorno (apagado por defecto);
 *   - el interruptor de Mongo no esta en `pending` (kill switch sin deploy);
 *   - token de formulario valido y con la edad humana adecuada;
 *   - menos de `maxPerHour` autoaprobaciones en la ultima hora (si no, cola);
 *   - el interruptor y los contadores se pudieron leer (si no, pending).
 *
 * Sin coste: no usa servicios de pago. Turnstile no esta implementado: si se
 * quisiera, iria detras de otra variable y de una cuenta externa de Nico.
 */

// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extension.
import { hmacSignature, safeEqual } from './hmac.ts';
// @ts-expect-error TS5097: idem.
import { DISPOSABLE_EMAIL_DOMAINS } from './disposable-domains.ts';
// @ts-expect-error TS5097: idem (modulo puro de locales, sin next/headers).
import { DEFAULT_LOCALE, type Locale } from '../i18n/locale.ts';
import esAuth from '../i18n/messages/es/auth.json' with { type: 'json' };
import enAuth from '../i18n/messages/en/auth.json' with { type: 'json' };

type Env = Record<string, string | undefined>;

export type GateSwitchMode = 'auto' | 'pending';

export const SIGNUP_BLOCKED_CODE = 'SIGNUP_BLOCKED';
export const SIGNUP_RATE_LIMITED_CODE = 'SIGNUP_RATE_LIMITED';
export const SIGNUP_EMAIL_NOT_ALLOWED_CODE = 'SIGNUP_EMAIL_NOT_ALLOWED';
// Copy de rechazo en los diccionarios (auth.signUp.gate*), consumido por acceso
// directo: el hook de auth no tiene provider de i18n (ver KNOWN_ORPHANS en
// scripts/check-i18n.mjs). El texto espanol es byte a byte el de siempre.
export const SIGNUP_BLOCKED_MESSAGE = esAuth.signUp.gateBlocked;
export const SIGNUP_RATE_LIMITED_MESSAGE = esAuth.signUp.gateRateLimited;
export const SIGNUP_EMAIL_NOT_ALLOWED_MESSAGE = esAuth.signUp.gateEmailNotAllowed;

const GATE_MESSAGES: Record<string, Record<Locale, string>> = {
    [SIGNUP_BLOCKED_CODE]: { es: esAuth.signUp.gateBlocked, en: enAuth.signUp.gateBlocked },
    [SIGNUP_RATE_LIMITED_CODE]: { es: esAuth.signUp.gateRateLimited, en: enAuth.signUp.gateRateLimited },
    [SIGNUP_EMAIL_NOT_ALLOWED_CODE]: { es: esAuth.signUp.gateEmailNotAllowed, en: enAuth.signUp.gateEmailNotAllowed },
};

/** Copy de rechazo en el idioma de la interfaz; codigo desconocido = bloqueo generico. */
export function gateRejectMessage(code: string, locale: Locale = DEFAULT_LOCALE): string {
    return (GATE_MESSAGES[code] ?? GATE_MESSAGES[SIGNUP_BLOCKED_CODE])[locale];
}

export type GateConfig = {
    /** ALLOW_AUTO_APPROVE=true (apagado por defecto: sin la variable, todo sigue pending). */
    enabled: boolean;
    /** Tope de autoaprobaciones por hora (global). Por encima, cola pending. */
    maxPerHour: number;
    /** Intentos de alta por IP y hora; por encima, 429. */
    maxPerIpPerHour: number;
    /** Autoaprobaciones por IP y hora: una IP no puede agotar el cupo global (DoS del cap). */
    maxApprovedPerIpPerHour: number;
    /** Edad minima del formulario (ms): un humano tarda mas que esto. */
    minFormAgeMs: number;
    /** Edad maxima del token del formulario (ms). */
    maxFormAgeMs: number;
};

function positiveInt(raw: string | undefined, fallback: number, max: number): number {
    const n = Number(raw);
    return Number.isInteger(n) && n > 0 && n <= max ? n : fallback;
}

export function resolveGateConfig(env: Env): GateConfig {
    return {
        enabled: env.ALLOW_AUTO_APPROVE === 'true',
        maxPerHour: positiveInt(env.AUTO_APPROVE_MAX_PER_HOUR, 10, 10_000),
        maxPerIpPerHour: positiveInt(env.SIGNUP_MAX_PER_IP_PER_HOUR, 5, 1_000),
        maxApprovedPerIpPerHour: positiveInt(env.SIGNUP_MAX_APPROVED_PER_IP_PER_HOUR, 2, 1_000),
        minFormAgeMs: positiveInt(env.SIGNUP_MIN_FORM_AGE_MS, 3_000, 600_000),
        maxFormAgeMs: positiveInt(env.SIGNUP_MAX_FORM_AGE_MS, 2 * 60 * 60 * 1000, 24 * 60 * 60 * 1000),
    };
}

/** Parte local y dominio de un email ya recortado; null si no tiene forma de email. */
function splitEmail(email: unknown): { local: string; domain: string } | null {
    if (typeof email !== 'string') return null;
    const value = email.trim().toLowerCase();
    const at = value.lastIndexOf('@');
    if (at <= 0 || at === value.length - 1) return null;
    return { local: value.slice(0, at), domain: value.slice(at + 1).replace(/\.+$/, '') };
}

/**
 * Clave de buzon: un buzon, una cuenta. Quita el `+alias` y, en Gmail, los
 * puntos y el dominio googlemail. Solo sirve para detectar duplicados; el
 * email real de la cuenta no cambia.
 */
export function emailMailboxKey(email: unknown): string {
    const parts = splitEmail(email);
    if (!parts) return '';
    let { local, domain } = parts;
    local = local.split('+')[0];
    if (domain === 'googlemail.com') domain = 'gmail.com';
    if (domain === 'gmail.com') local = local.replace(/\./g, '');
    return local ? `${local}@${domain}` : '';
}

/** true si el dominio (o un dominio padre) esta en la lista de desechables. */
export function isDisposableEmail(email: unknown, list: ReadonlySet<string> = DISPOSABLE_EMAIL_DOMAINS): boolean {
    const parts = splitEmail(email);
    if (!parts) return false;
    const labels = parts.domain.split('.');
    for (let i = 0; i < labels.length - 1; i++) {
        if (list.has(labels.slice(i).join('.'))) return true;
    }
    return false;
}

/** Token del formulario: `emitidoMs.firma`. Lo emite el servidor al montar el formulario. */
export function createFormToken(args: { secret: string; nowMs?: number }): string {
    const issued = String(args.nowMs ?? Date.now());
    return `${issued}.${hmacSignature(`signup-form.${issued}`, args.secret)}`;
}

export type FormTokenVerdict = 'ok' | 'missing' | 'invalid' | 'too_fast' | 'expired' | 'used';

export function verifyFormToken(
    token: unknown,
    secret: string | undefined,
    config: Pick<GateConfig, 'minFormAgeMs' | 'maxFormAgeMs'>,
    nowMs: number = Date.now(),
): FormTokenVerdict {
    if (typeof token !== 'string' || token === '') return 'missing';
    if (!secret) return 'invalid';
    const parts = token.split('.');
    if (parts.length !== 2 || !/^[0-9]{10,16}$/.test(parts[0]) || !parts[1]) return 'invalid';
    if (!safeEqual(parts[1], hmacSignature(`signup-form.${parts[0]}`, secret))) return 'invalid';
    const age = nowMs - Number(parts[0]);
    if (age < config.minFormAgeMs) return 'too_fast';
    if (age > config.maxFormAgeMs) return 'expired';
    return 'ok';
}

export type GateInputs = {
    config: GateConfig;
    email: unknown;
    /** Campo trampa del formulario (debe llegar vacio). */
    honeypot: unknown;
    formToken: FormTokenVerdict;
    /** null = no se pudo leer (error de BD): fail-closed a pending. */
    switchMode: GateSwitchMode | null;
    /**
     * `ipAttemptsThisHour` y `approvedThisHour` ya cuentan ESTE intento (contador
     * atomico por hora, ver signup-gate-store.ts). null = no se pudo leer.
     */
    counters: {
        ipAttemptsThisHour: number;
        approvedThisHour: number;
        mailboxAlreadyUsed: boolean;
    } | null;
};

export type GateDecision =
    | { action: 'reject'; status: 400 | 403 | 429; code: string; message: string; reason: string }
    | { action: 'approve'; reason: 'auto' }
    | { action: 'pending'; reason: string };

export function evaluateSignup(input: GateInputs): GateDecision {
    // Neutral hasta ALLOW_AUTO_APPROVE=true: la puerta apagada no cambia nada del
    // alta actual (ni rechazos, ni lecturas, ni escrituras).
    if (!input.config.enabled) return { action: 'pending', reason: 'disabled' };
    // Rechazos duros: abuso claro, independientes de si la autoaprobacion esta activa.
    if (typeof input.honeypot === 'string' ? input.honeypot.trim() !== '' : input.honeypot != null) {
        return { action: 'reject', status: 400, code: SIGNUP_BLOCKED_CODE, message: SIGNUP_BLOCKED_MESSAGE, reason: 'honeypot' };
    }
    if (isDisposableEmail(input.email)) {
        return { action: 'reject', status: 403, code: SIGNUP_EMAIL_NOT_ALLOWED_CODE, message: SIGNUP_EMAIL_NOT_ALLOWED_MESSAGE, reason: 'disposable' };
    }
    if (input.counters && input.counters.ipAttemptsThisHour > input.config.maxPerIpPerHour) {
        return { action: 'reject', status: 429, code: SIGNUP_RATE_LIMITED_CODE, message: SIGNUP_RATE_LIMITED_MESSAGE, reason: 'ip_rate' };
    }
    if (input.counters?.mailboxAlreadyUsed) {
        return { action: 'reject', status: 403, code: SIGNUP_EMAIL_NOT_ALLOWED_CODE, message: SIGNUP_EMAIL_NOT_ALLOWED_MESSAGE, reason: 'mailbox_duplicate' };
    }
    // Todo lo demas: solo se autoaprueba con todas las condiciones; si no, pending.
    if (input.switchMode !== 'auto') return { action: 'pending', reason: input.switchMode === null ? 'switch_unreadable' : 'kill_switch' };
    if (!input.counters) return { action: 'pending', reason: 'counters_unreadable' };
    if (input.formToken !== 'ok') return { action: 'pending', reason: `form_${input.formToken}` };
    if (input.counters.approvedThisHour > input.config.maxPerHour) return { action: 'pending', reason: 'hourly_cap' };
    return { action: 'approve', reason: 'auto' };
}

/**
 * Cupos de una cuenta nueva (menos de `NEW_ACCOUNT_DAYS` dias): el backend los
 * lee de la misma politica para que front y data-engine no digan cosas
 * distintas. Tesis LLM por dia: 2 (orden de Nico, 0 EUR).
 */
export const NEW_ACCOUNT_DAYS = 7;
export const NEW_ACCOUNT_THESES_PER_DAY = 2;

/**
 * Token del kill switch (alcance propio, distinto del token del listado de
 * pendientes): `gate.expires.firma`, va en la cabecera Authorization: Bearer.
 */
export const GATE_ADMIN_TOKEN_TTL_MS = 24 * 60 * 60 * 1000;

export function createGateAdminToken(args: { secret: string; nowMs?: number; ttlMs?: number }): string {
    const expires = Math.floor(((args.nowMs ?? Date.now()) + (args.ttlMs ?? GATE_ADMIN_TOKEN_TTL_MS)) / 1000);
    return `gate.${expires}.${hmacSignature(`signup-gate-admin.${expires}`, args.secret)}`;
}

export function verifyGateAdminToken(token: unknown, secret: string | undefined, nowMs: number = Date.now()): boolean {
    if (typeof token !== 'string' || !secret) return false;
    const parts = token.split('.');
    if (parts.length !== 3 || parts[0] !== 'gate' || !/^[0-9]{1,12}$/.test(parts[1]) || !parts[2]) return false;
    if (Number(parts[1]) * 1000 < nowMs) return false;
    return safeEqual(parts[2], hmacSignature(`signup-gate-admin.${parts[1]}`, secret));
}
