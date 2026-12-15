/**
 * Proveedores OAuth (Google, Apple, GitHub): reglas puras de configuración.
 *
 * Un proveedor solo existe si sus credenciales están completas en el
 * entorno: sin ellas no se registra en better-auth y la UI no pinta su
 * botón (nunca un botón muerto). Lo comparten el servidor
 * (`lib/better-auth/oauth.ts`, que construye `socialProviders`) y las
 * páginas de acceso (que solo reciben los ids configurados, jamás los
 * secretos). Guía de alta de credenciales: docs/auth/oauth.md.
 *
 * Apple no emite un secreto estático: el `clientSecret` es un JWT ES256
 * firmado con la clave .p8. Se aceptan dos formas:
 * - APPLE_CLIENT_ID + APPLE_TEAM_ID + APPLE_KEY_ID + APPLE_PRIVATE_KEY
 *   (recomendada: el servidor firma y renueva el JWT solo), o
 * - APPLE_CLIENT_ID + APPLE_CLIENT_SECRET (JWT pregenerado; caduca en
 *   como mucho 6 meses y hay que rotarlo a mano).
 */

export type OAuthProviderId = 'google' | 'apple' | 'github';

/** Orden de pintado en sign-in/sign-up. */
export const OAUTH_PROVIDER_IDS: readonly OAuthProviderId[] = ['google', 'apple', 'github'];

type Env = Record<string, string | undefined>;

function clean(value: string | undefined): string {
    return (value ?? '').trim();
}

export type OAuthProviderConfig =
    | { id: 'google' | 'github'; clientId: string; clientSecret: string }
    | {
          id: 'apple';
          clientId: string;
          /** JWT pregenerado (APPLE_CLIENT_SECRET); '' si se firma con la clave. */
          clientSecret: string;
          teamId: string;
          keyId: string;
          privateKey: string;
          appBundleIdentifier: string;
      };

/** Configuración completa de cada proveedor presente en el entorno. */
export function resolveOAuthProviders(env: Env): OAuthProviderConfig[] {
    const out: OAuthProviderConfig[] = [];

    const googleId = clean(env.GOOGLE_CLIENT_ID);
    const googleSecret = clean(env.GOOGLE_CLIENT_SECRET);
    if (googleId && googleSecret) {
        out.push({ id: 'google', clientId: googleId, clientSecret: googleSecret });
    }

    const appleId = clean(env.APPLE_CLIENT_ID);
    const appleSecret = clean(env.APPLE_CLIENT_SECRET);
    const appleTeamId = clean(env.APPLE_TEAM_ID);
    const appleKeyId = clean(env.APPLE_KEY_ID);
    // La clave .p8 suele pegarse con los saltos escapados (\n literales).
    const applePrivateKey = clean(env.APPLE_PRIVATE_KEY).replace(/\\n/g, '\n');
    if (appleId && (appleSecret || (appleTeamId && appleKeyId && applePrivateKey))) {
        out.push({
            id: 'apple',
            clientId: appleId,
            clientSecret: appleSecret,
            teamId: appleTeamId,
            keyId: appleKeyId,
            privateKey: applePrivateKey,
            appBundleIdentifier: clean(env.APPLE_APP_BUNDLE_IDENTIFIER),
        });
    }

    const githubId = clean(env.GITHUB_CLIENT_ID);
    const githubSecret = clean(env.GITHUB_CLIENT_SECRET);
    if (githubId && githubSecret) {
        out.push({ id: 'github', clientId: githubId, clientSecret: githubSecret });
    }

    return out;
}

/** Solo los ids configurados: es lo único que viaja a las páginas. */
export function configuredOAuthProviderIds(env: Env): OAuthProviderId[] {
    return resolveOAuthProviders(env).map((provider) => provider.id);
}

export function isOAuthProviderId(value: unknown): value is OAuthProviderId {
    return value === 'google' || value === 'apple' || value === 'github';
}

/**
 * Proveedor de un callback de better-auth. El `ctx.path` de los
 * databaseHooks puede venir como plantilla (`/callback/:id`, con el id en
 * `ctx.params.id`) o ya resuelto (`/callback/google`): se aceptan ambas.
 */
export function oauthProviderFromCallback(
    path: string | undefined,
    params?: Record<string, unknown> | null,
): OAuthProviderId | null {
    if (!path) return null;
    const match = /^\/callback\/([^/]+)$/.exec(path);
    if (!match) return null;
    const segment = match[1] === ':id' ? params?.id : match[1];
    return isOAuthProviderId(segment) ? segment : null;
}

/**
 * El proveedor afirma que el email está verificado. Apple puede mandar el
 * claim como string "true" en el id_token; better-auth lo normaliza, pero
 * la puerta de alta no depende de esa normalización.
 */
export function providerEmailVerified(value: unknown): boolean {
    return value === true || value === 'true';
}

/** Nombre del proveedor saneado para el documento user (sin saltos ni control). */
export function sanitizeOAuthName(value: unknown, fallbackEmail: string): string {
    const raw = typeof value === 'string' ? value : '';
    const cleaned = raw.replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 120);
    if (cleaned) return cleaned;
    const local = fallbackEmail.split('@')[0]?.trim();
    return local ? local.slice(0, 120) : 'Usuario';
}
