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

/**
 * Decisión pura del alta OAuth (la aplica el hook de creación de usuario en
 * `lib/better-auth/auth.ts`): la cuenta nueva solo nace —y nace aprobada,
 * sin aprobación manual— si el proveedor verificó el email y la política de
 * alta admite ese email (escotilla `ALLOW_PUBLIC_SIGNUP=false` y lista de
 * invitados siguen mandando). El orden importa: primero verificación,
 * después admisión, igual que el hook histórico.
 */
export type OAuthSignupDecision =
    | { ok: true; email: string; name: string }
    | { ok: false; code: 'OAUTH_EMAIL_NOT_VERIFIED' | 'SIGNUP_NOT_INVITED' };

export function decideOAuthSignup(input: {
    email: unknown;
    emailVerified: unknown;
    name: unknown;
    /** `isEmailAllowedToSignUp(email, signupPolicy)` ya resuelto por el hook. */
    emailAllowed: boolean;
}): OAuthSignupDecision {
    const email = typeof input.email === 'string' ? input.email.trim().toLowerCase() : '';
    if (!email || !providerEmailVerified(input.emailVerified)) {
        return { ok: false, code: 'OAUTH_EMAIL_NOT_VERIFIED' };
    }
    if (!input.emailAllowed) {
        return { ok: false, code: 'SIGNUP_NOT_INVITED' };
    }
    return { ok: true, email, name: sanitizeOAuthName(input.name, email) };
}

/**
 * Clave i18n del aviso de `/sign-in?error=` tras un callback OAuth fallido.
 * Better Auth devuelve códigos propios (`account_not_linked`,
 * `unable_to_create_user`, `unable_to_create_session`, `signup_disabled`)
 * o el del proveedor (`access_denied` al cancelar); los hooks de GerarAI
 * pueden propagar los suyos (`OAUTH_EMAIL_NOT_VERIFIED`,
 * `SIGNUP_NOT_INVITED`, `ACCOUNT_PENDING`, `ACCOUNT_REJECTED`). Cada rama
 * conocida dice qué pasó y qué hacer; lo desconocido cae en el genérico.
 */
export type OAuthErrorMessageKey =
    | 'auth.social.errorNotLinked'
    | 'auth.social.errorEmailNotVerified'
    | 'auth.social.errorCancelled'
    | 'auth.social.errorSignupClosed'
    | 'auth.social.errorNoSession'
    | 'auth.social.errorGeneric';

export function oauthErrorMessageKey(code: string): OAuthErrorMessageKey {
    switch (code) {
        case 'account_not_linked':
            return 'auth.social.errorNotLinked';
        case 'email_not_verified':
        case 'OAUTH_EMAIL_NOT_VERIFIED':
            return 'auth.social.errorEmailNotVerified';
        case 'access_denied':
            return 'auth.social.errorCancelled';
        case 'signup_disabled':
        case 'SIGNUP_NOT_INVITED':
        case 'unable_to_create_user':
            return 'auth.social.errorSignupClosed';
        case 'ACCOUNT_PENDING':
        case 'ACCOUNT_REJECTED':
        case 'unable_to_create_session':
            return 'auth.social.errorNoSession';
        default:
            return 'auth.social.errorGeneric';
    }
}
