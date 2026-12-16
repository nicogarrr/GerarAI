import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto';

import { getLlmSettings, saveLlmSettings } from '@/lib/actions/llm-settings.actions';
import { safeEqual } from '@/lib/auth/hmac';
import { siteUrl } from '@/lib/config/site';

/**
 * «Conectar OpenRouter» (OAuth PKCE oficial de OpenRouter, sin registro de
 * app): el usuario autoriza en openrouter.ai y GerarAI recibe una clave de
 * su cuenta, que se guarda cifrada igual que una clave BYOK pegada a mano.
 *
 * El code_verifier nunca llega al cliente en claro: viaja en una cookie
 * httpOnly cifrada con AES-256-GCM (clave derivada de BETTER_AUTH_SECRET),
 * ligada al usuario de la sesión y a un `state` anti-CSRF de un solo uso
 * (la cookie se borra en el callback, salga bien o mal).
 */

export const OPENROUTER_OAUTH_COOKIE = 'gerarai_openrouter_oauth';
export const OPENROUTER_OAUTH_TTL_SECONDS = 600;
const CALLBACK_PATH = '/api/settings/llm/openrouter/callback';

type PendingFlow = { verifier: string; state: string; userId: string; expiresAt: number };

function cookieKey(secret: string): Buffer {
    return createHash('sha256').update(`gerarai-openrouter-oauth:${secret}`).digest();
}

function sealFlow(flow: PendingFlow, secret: string): string {
    const iv = randomBytes(12);
    const cipher = createCipheriv('aes-256-gcm', cookieKey(secret), iv);
    const ciphertext = Buffer.concat([
        cipher.update(JSON.stringify(flow), 'utf8'),
        cipher.final(),
    ]);
    return [iv, cipher.getAuthTag(), ciphertext]
        .map((part) => part.toString('base64url'))
        .join('.');
}

function openFlow(sealed: string, secret: string): PendingFlow | null {
    const parts = sealed.split('.');
    if (parts.length !== 3) return null;
    try {
        const [iv, tag, ciphertext] = parts.map((part) => Buffer.from(part, 'base64url'));
        const decipher = createDecipheriv('aes-256-gcm', cookieKey(secret), iv);
        decipher.setAuthTag(tag);
        const plain = Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString('utf8');
        const flow = JSON.parse(plain) as Partial<PendingFlow>;
        if (
            typeof flow.verifier !== 'string' || !flow.verifier
            || typeof flow.state !== 'string' || !flow.state
            || typeof flow.userId !== 'string' || !flow.userId
            || typeof flow.expiresAt !== 'number' || flow.expiresAt < Date.now()
        ) return null;
        return flow as PendingFlow;
    } catch {
        return null;
    }
}

export function openRouterOAuthCookieOptions() {
    return {
        httpOnly: true,
        sameSite: 'lax' as const,
        secure: siteUrl().startsWith('https://'),
        path: '/api/settings/llm/openrouter',
        maxAge: OPENROUTER_OAUTH_TTL_SECONDS,
    };
}

/** URL de autorización de OpenRouter + cookie sellada para el callback. */
export function startOpenRouterOAuth(userId: string, secret: string): { url: string; cookieValue: string } {
    const verifier = randomBytes(32).toString('base64url');
    const state = randomBytes(32).toString('base64url');
    const challenge = createHash('sha256').update(verifier).digest('base64url');
    const params = new URLSearchParams({
        callback_url: `${siteUrl()}${CALLBACK_PATH}`,
        code_challenge: challenge,
        code_challenge_method: 'S256',
        key_label: 'GerarAI',
        state,
    });
    const flow: PendingFlow = {
        verifier,
        state,
        userId,
        expiresAt: Date.now() + OPENROUTER_OAUTH_TTL_SECONDS * 1000,
    };
    return { url: `https://openrouter.ai/auth?${params.toString()}`, cookieValue: sealFlow(flow, secret) };
}

/**
 * Callback: valida state + usuario de sesión, intercambia el código por la
 * clave en el servidor y la guarda cifrada vía el mismo PUT BYOK de siempre.
 * Devuelve true solo si la clave quedó guardada. Nunca devuelve la clave.
 */
export async function finishOpenRouterOAuth(args: {
    userId: string;
    secret: string;
    cookieValue: string | undefined;
    code: string | null;
    state: string | null;
}): Promise<boolean> {
    if (!args.cookieValue || !args.code || !args.state) return false;
    const flow = openFlow(args.cookieValue, args.secret);
    if (!flow || flow.userId !== args.userId || !safeEqual(args.state, flow.state)) return false;

    // Sin cifrado disponible no se crea una clave en OpenRouter que luego
    // no se podría guardar.
    const current = await getLlmSettings().catch(() => null);
    if (!current || !current.encryption_available) return false;

    let key: unknown;
    try {
        const response = await fetch('https://openrouter.ai/api/v1/auth/keys', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                code: args.code,
                code_verifier: flow.verifier,
                code_challenge_method: 'S256',
            }),
            signal: AbortSignal.timeout(15_000),
        });
        if (!response.ok) return false;
        key = ((await response.json().catch(() => null)) as { key?: unknown } | null)?.key;
    } catch {
        return false;
    }
    if (typeof key !== 'string' || !key.startsWith('sk-or-')) return false;

    const alreadyOpenRouter = current.source === 'tenant' && current.provider === 'openrouter';
    const defaultModel = current.providers.find((entry) => entry.id === 'openrouter')?.default_model;
    const model = alreadyOpenRouter && current.model ? current.model : defaultModel;
    if (!model) return false;
    try {
        await saveLlmSettings({
            provider: 'openrouter',
            model,
            base_url: null,
            fallback_model: alreadyOpenRouter ? current.fallback_model : null,
            reasoning_effort: alreadyOpenRouter ? current.reasoning_effort : null,
            enabled: true,
            api_key: key,
        });
        return true;
    } catch {
        return false;
    }
}
