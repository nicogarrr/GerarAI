import { createPrivateKey, sign } from 'node:crypto';
import type { BetterAuthOptions } from 'better-auth';
import {
    OAUTH_PROVIDER_IDS,
    resolveOAuthProviders,
    type OAuthProviderConfig,
    type OAuthProviderId,
} from '@/lib/auth/oauth-providers';

/**
 * Construye `socialProviders` de better-auth desde el entorno.
 *
 * Solo entran los proveedores con credenciales completas
 * (`lib/auth/oauth-providers.ts`): sin credenciales el proveedor no se
 * registra y la UI no pinta su botón. Todos exigen email verificado por
 * el proveedor antes de crear sesión (`requireEmailVerification` por
 * proveedor, independiente del de email+contraseña): Google, Apple y
 * GitHub reportan un `email_verified` fiable para la dirección que
 * devuelven. Guía de alta: docs/auth/oauth.md.
 */

type SocialProviders = NonNullable<BetterAuthOptions['socialProviders']>;

function base64url(input: string): string {
    return Buffer.from(input).toString('base64url');
}

/**
 * Client secret de Apple: JWT ES256 firmado con la clave .p8.
 * Apple rechaza caducidades de más de 6 meses; se firman 150 días y el
 * getter de abajo lo renueva cada 30 días sin reiniciar el servidor.
 */
export function appleClientSecret(
    config: { clientId: string; teamId: string; keyId: string; privateKey: string },
    nowSeconds = Math.floor(Date.now() / 1000),
): string {
    const header = base64url(JSON.stringify({ alg: 'ES256', kid: config.keyId, typ: 'JWT' }));
    const payload = base64url(JSON.stringify({
        iss: config.teamId,
        iat: nowSeconds,
        exp: nowSeconds + 150 * 24 * 60 * 60,
        aud: 'https://appleid.apple.com',
        sub: config.clientId,
    }));
    const signingInput = `${header}.${payload}`;
    const signature = sign('sha256', Buffer.from(signingInput), {
        key: createPrivateKey(config.privateKey),
        dsaEncoding: 'ieee-p1363',
    });
    return `${signingInput}.${signature.toString('base64url')}`;
}

function appleProvider(config: Extract<OAuthProviderConfig, { id: 'apple' }>) {
    const common = {
        clientId: config.clientId,
        requireEmailVerification: true,
        ...(config.appBundleIdentifier
            ? { appBundleIdentifier: config.appBundleIdentifier }
            : {}),
    };
    if (config.clientSecret) {
        // JWT pregenerado: caduca en ≤6 meses; rotarlo es tarea manual
        // documentada en docs/auth/oauth.md.
        return { ...common, clientSecret: config.clientSecret };
    }
    // Getter: better-auth lee el secreto en cada intercambio de código,
    // así la renovación no exige reiniciar. No extender este objeto con
    // spread: leería el getter una sola vez y congelaría el JWT.
    let cached = '';
    let mintedAt = 0;
    return {
        ...common,
        get clientSecret(): string {
            const now = Math.floor(Date.now() / 1000);
            if (!cached || now - mintedAt > 30 * 24 * 60 * 60) {
                cached = appleClientSecret(config, now);
                mintedAt = now;
            }
            return cached;
        },
    };
}

/** true si la clave .p8 de Apple parsea como clave EC utilizable. */
function appleKeyUsable(config: Extract<OAuthProviderConfig, { id: 'apple' }>): boolean {
    if (config.clientSecret) return true;
    try {
        // Firmar una vez al arrancar: una clave corrupta desactiva Apple
        // (botón oculto) en lugar de romper cada intento de login.
        appleClientSecret(config);
        return true;
    } catch {
        console.warn('[auth] APPLE_PRIVATE_KEY no es una clave .p8 válida: Sign in with Apple queda desactivado.');
        return false;
    }
}

export function buildSocialProviders(
    env: Record<string, string | undefined> = process.env,
): SocialProviders | undefined {
    const providers: Record<string, unknown> = {};
    for (const config of resolveOAuthProviders(env)) {
        if (config.id === 'apple') {
            if (appleKeyUsable(config)) providers.apple = appleProvider(config);
        } else {
            providers[config.id] = {
                clientId: config.clientId,
                clientSecret: config.clientSecret,
                requireEmailVerification: true,
            };
        }
    }
    return Object.keys(providers).length > 0
        ? (providers as SocialProviders)
        : undefined;
}

/**
 * Ids que las páginas de acceso pueden pintar: los proveedores que de
 * verdad quedan registrados. Difiere de `configuredOAuthProviderIds`
 * cuando las credenciales están completas pero no son utilizables (clave
 * .p8 de Apple corrupta): pintar ese botón sería un botón muerto, porque
 * `/sign-in/social` respondería que el proveedor no existe.
 */
export function usableOAuthProviderIds(
    env: Record<string, string | undefined> = process.env,
): OAuthProviderId[] {
    const providers = buildSocialProviders(env);
    if (!providers) return [];
    return OAUTH_PROVIDER_IDS.filter((id) => id in providers);
}

/** Apple devuelve el callback con un POST cross-site desde su dominio. */
export function oauthTrustedOrigins(
    env: Record<string, string | undefined> = process.env,
): string[] {
    return usableOAuthProviderIds(env).includes('apple')
        ? ['https://appleid.apple.com']
        : [];
}
