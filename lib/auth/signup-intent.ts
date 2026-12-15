/**
 * Intención previa al registro: a dónde quería ir el visitante
 * (`?next=`, saneado como en el login) y qué quería preguntar al
 * Cerebro (`?prompt=`). Antes el alta mandaba siempre a /inicio y la
 * pregunta se perdía; con cuenta pendiente, además, el primer login
 * llegaba días después sin rastro de la intención.
 *
 * La intención se guarda en localStorage (este navegador, 7 días) al
 * abrir el alta y se consume una sola vez: al entrar directo tras el
 * registro o en el primer login posterior a la aprobación. El prompt
 * nunca se envía solo: queda como borrador en el Cerebro.
 */
import { DEFAULT_AFTER_SIGN_IN, safeInternalPath } from './safe-redirect';

export interface SignupIntent {
    next: string;
    prompt: string | null;
    at: number;
}

export const SIGNUP_INTENT_STORAGE_KEY = 'gerarai:signup-intent';
export const SIGNUP_INTENT_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
const MAX_PROMPT_LENGTH = 2000;

/** Intención desde los parámetros de /sign-up; null si no aporta nada. */
export function signupIntentFromParams(
    params: { next?: unknown; prompt?: unknown },
    now: number = Date.now(),
): SignupIntent | null {
    const next = safeInternalPath(params.next);
    const rawPrompt = Array.isArray(params.prompt) ? params.prompt[0] : params.prompt;
    const prompt = typeof rawPrompt === 'string' && rawPrompt.trim()
        ? rawPrompt.trim().slice(0, MAX_PROMPT_LENGTH)
        : null;
    if (next === DEFAULT_AFTER_SIGN_IN && !prompt) return null;
    return { next, prompt, at: now };
}

export function parseSignupIntent(raw: string | null, now: number = Date.now()): SignupIntent | null {
    if (!raw) return null;
    try {
        const parsed = JSON.parse(raw) as Partial<SignupIntent> | null;
        if (!parsed || typeof parsed.at !== 'number') return null;
        const age = now - parsed.at;
        if (!Number.isFinite(age) || age < 0 || age > SIGNUP_INTENT_MAX_AGE_MS) return null;
        const next = safeInternalPath(parsed.next);
        const prompt = typeof parsed.prompt === 'string' && parsed.prompt.trim()
            ? parsed.prompt.trim().slice(0, MAX_PROMPT_LENGTH)
            : null;
        if (next === DEFAULT_AFTER_SIGN_IN && !prompt) return null;
        return { next, prompt, at: parsed.at };
    } catch {
        return null;
    }
}

/** Guarda la intención (si la hay) para consumirla tras registro/login. */
export function storeSignupIntent(intent: SignupIntent | null): void {
    if (!intent || typeof window === 'undefined') return;
    try {
        window.localStorage.setItem(SIGNUP_INTENT_STORAGE_KEY, JSON.stringify(intent));
    } catch { /* storage no disponible: la navegación inmediata sigue funcionando */ }
}

/** Lee y borra la intención guardada: se aplica una sola vez. */
export function takeSignupIntent(now: number = Date.now()): SignupIntent | null {
    if (typeof window === 'undefined') return null;
    try {
        const raw = window.localStorage.getItem(SIGNUP_INTENT_STORAGE_KEY);
        if (raw !== null) window.localStorage.removeItem(SIGNUP_INTENT_STORAGE_KEY);
        return parseSignupIntent(raw, now);
    } catch {
        return null;
    }
}

/** Enlace a /sign-up conservando destino y pregunta (desde login/CTAs). */
export function signUpHrefFor(intent: SignupIntent | null): string {
    if (!intent) return '/sign-up';
    const params = new URLSearchParams();
    if (intent.next !== DEFAULT_AFTER_SIGN_IN) params.set('next', intent.next);
    if (intent.prompt) params.set('prompt', intent.prompt);
    const query = params.toString();
    return query ? `/sign-up?${query}` : '/sign-up';
}

/** Lee la intención sin consumirla (el Cerebro decide si toca aplicarla). */
export function peekSignupIntent(now: number = Date.now()): SignupIntent | null {
    if (typeof window === 'undefined') return null;
    try {
        return parseSignupIntent(window.localStorage.getItem(SIGNUP_INTENT_STORAGE_KEY), now);
    } catch {
        return null;
    }
}
