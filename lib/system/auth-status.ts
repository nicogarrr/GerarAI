import { CANONICAL_PUBLIC_HOST, siteUrl, trustedSiteOrigins } from '@/lib/config/site';

/**
 * Componente «auth» de /estado (auditoría experto 2026-12-15): la página
 * decía «web operativa (13 de 15)» con el login roto, porque el acceso no
 * era un componente comprobado. Esta sonda NO inicia sesión ni usa
 * credenciales (un POST de login de mentira consumiría el cupo
 * anti-fuerza-bruta de Better Auth y podría bloquear a usuarios reales):
 * valida la configuración de la que depende el login, que es donde estaba
 * el fallo (orígenes de confianza).
 *
 * Degradado si:
 * - La URL pública o la de Better Auth no parsea, o su origen no está en
 *   `trustedSiteOrigins()` (el login desde ese origen se rechaza).
 * - En producción, el origen canónico o su `www` no son de confianza: la
 *   app se sirve en ambos y entrar desde el que falte falla aunque el
 *   resto de componentes responda.
 * - En producción, la URL pública/de auth es http o localhost, o falta un
 *   secreto de sesión de al menos 32 caracteres (solo se mira la longitud,
 *   nunca el valor, y nunca sale de aquí).
 *
 * No toca el código de auth/login: solo lee la misma configuración que
 * ese código consume (`lib/config/site`), así que si el arreglo de
 * orígenes llega por otro frente, este componente pasa a ok solo.
 */
export type AuthComponentStatus = 'ok' | 'degraded';

type AuthEnv = Record<string, string | undefined>;

function originOf(raw: string | undefined): string | null {
    if (!raw) return null;
    try {
        return new URL(raw).origin;
    } catch {
        return null;
    }
}

export function authComponentStatus(env: AuthEnv = process.env): AuthComponentStatus {
    const production = env.NODE_ENV === 'production' || env.APP_ENV === 'production';
    const trusted = new Set(trustedSiteOrigins(env));

    // Origen público (siteUrl ya cae a BETTER_AUTH_URL/localhost) y, si está
    // declarado aparte, el baseURL de Better Auth: ambos deben poder
    // iniciar sesión, es decir, ser orígenes de confianza.
    const publicOrigin = originOf(siteUrl(env));
    if (!publicOrigin || !trusted.has(publicOrigin)) return 'degraded';
    if (env.BETTER_AUTH_URL) {
        const authOrigin = originOf(env.BETTER_AUTH_URL.trim());
        if (!authOrigin || !trusted.has(authOrigin)) return 'degraded';
    }

    if (!production) return 'ok';

    // Producción: nada de http/localhost como origen público o de auth.
    for (const origin of [publicOrigin, originOf(env.BETTER_AUTH_URL?.trim())]) {
        if (!origin) continue;
        const url = new URL(origin);
        if (url.protocol !== 'https:' || url.hostname === 'localhost') return 'degraded';
    }
    // La app se sirve en el canónico y en su www: si uno no es de
    // confianza, el login desde ahí está roto aunque /estado responda.
    for (const host of [CANONICAL_PUBLIC_HOST, `www.${CANONICAL_PUBLIC_HOST}`]) {
        if (!trusted.has(`https://${host}`)) return 'degraded';
    }
    const secret = env.BETTER_AUTH_SECRET ?? '';
    if (secret.trim().length < 32) return 'degraded';
    return 'ok';
}
