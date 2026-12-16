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

/**
 * Sonda runtime del acceso (2026-12-16): la configuración válida no basta.
 * El 15-dic el login cayó con «trustedSiteOrigins is not defined» —un
 * ReferenceError al construir la instancia de Better Auth— con el entorno
 * ya correcto: una sonda solo-configuración habría dicho «ok» con la
 * puerta cerrada. Esta sonda ejerce el mismo camino que /api/auth/[...all]
 * (getAuth + handler) contra el endpoint de vida de Better Auth
 * (GET /api/auth/ok), sin credenciales y sin POST de login (no consume
 * cupo anti-fuerza-bruta ni crea sesiones).
 *
 * Solo en producción: en desarrollo/tests la instancia puede no tener
 * Mongo ni secreto y el resultado sería un falso degradado permanente;
 * ahí manda la sonda de configuración. La importación es dinámica para
 * que readiness/estado no arrastren Better Auth+Mongo al cargar el módulo
 * ni creen ciclos: solo se paga al sondear, y el resultado va cacheado
 * 5 s por public-probe-cache en las rutas que lo usan.
 */
export type AuthRuntimeCheck = 'ok' | 'error:config' | 'error:runtime' | 'error:timeout';

type AuthHandlerLoader = () => Promise<{
    handler: (request: Request) => Promise<Response>;
}>;

const AUTH_RUNTIME_TIMEOUT_MS = 3_000;

async function defaultLoadAuth() {
    const { getAuth } = await import('@/lib/better-auth/auth');
    return getAuth();
}

export async function authRuntimeCheck(
    env: AuthEnv = process.env,
    loadAuth: AuthHandlerLoader = defaultLoadAuth,
): Promise<AuthRuntimeCheck> {
    if (authComponentStatus(env) !== 'ok') return 'error:config';
    const production = env.NODE_ENV === 'production' || env.APP_ENV === 'production';
    if (!production) return 'ok';
    const origin = originOf(siteUrl(env));
    if (!origin) return 'error:config';
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        const probe = (async (): Promise<AuthRuntimeCheck> => {
            const auth = await loadAuth();
            const res = await auth.handler(
                new Request(`${origin}/api/auth/ok`, {
                    headers: { origin },
                }),
            );
            if (res.status !== 200) return 'error:runtime';
            const body: unknown = await res.json().catch(() => null);
            return typeof body === 'object' && body !== null
                && (body as { ok?: unknown }).ok === true
                ? 'ok'
                : 'error:runtime';
        })();
        const timeout = new Promise<AuthRuntimeCheck>((resolve) => {
            timer = setTimeout(() => resolve('error:timeout'), AUTH_RUNTIME_TIMEOUT_MS);
        });
        return await Promise.race([probe, timeout]);
    } catch {
        return 'error:runtime';
    } finally {
        if (timer) clearTimeout(timer);
    }
}
