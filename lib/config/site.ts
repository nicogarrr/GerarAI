/**
 * Origen canonico del sitio (una sola fuente para sitemap.xml, robots.txt,
 * metadataBase y cualquier URL absoluta publica).
 *
 * Antes cada fichero repetia `process.env.BETTER_AUTH_URL ||
 * 'http://localhost:3000'`, y los tres acababan con barras distintas segun
 * quien los escribiera (`/sitemap.xml` vs `//sitemap.xml`). Se resuelve y se
 * normaliza aqui, sin barra final.
 *
 * Solo usar desde servidor (sitemap y robots se evaluan en el servidor).
 */
export function siteUrl(
    env: Record<string, string | undefined> = process.env,
): string {
    const raw =
        env.NEXT_PUBLIC_SITE_URL || env.BETTER_AUTH_URL || 'http://localhost:3000';
    return raw.replace(/\/+$/, '');
}

/**
 * Base para `metadataBase` (canonical y Open Graph absolutos).
 *
 * Sale de la misma fuente que sitemap/robots, con un unico suelo: en
 * produccion sin variables de entorno, el dominio publico canonico
 * `https://gerarai.es` en vez de localhost (un canonico a localhost
 * desindexa la landing).
 */
export function metadataBaseUrl(
    env: Record<string, string | undefined> = process.env,
): string {
    const base = siteUrl(env);
    if (env.NODE_ENV === 'production' && /^https?:\/\/localhost(:\d+)?$/.test(base)) {
        return 'https://gerarai.es';
    }
    return base;
}

/** Host publico canonico de produccion. */
export const CANONICAL_PUBLIC_HOST = 'gerarai.es';

/**
 * Hosts en los que la app puede servirse y generar enlaces absolutos con
 * token (p. ej. la suscripcion de calendario). Nunca sale de una cabecera
 * sin contrastar: el conjunto se construye solo desde el entorno.
 *
 * - Host de `NEXT_PUBLIC_SITE_URL` y de `BETTER_AUTH_URL` (si son URLs).
 * - `SITE_TRUSTED_HOSTS`: lista separada por comas con hosts extra que
 *   la instalacion sirva de verdad (p. ej. `www.gerarai.es`). Ningun host
 *   extra va hardcodeado: si una instalacion sirve un alias, lo declara
 *   en su entorno (ver docs/DOMAIN_MIGRATION.md).
 * - El host canonico `gerarai.es`, siempre.
 */
export function trustedSiteHosts(
    env: Record<string, string | undefined> = process.env,
): Set<string> {
    const hosts = new Set<string>([CANONICAL_PUBLIC_HOST]);
    for (const raw of [env.NEXT_PUBLIC_SITE_URL, env.BETTER_AUTH_URL]) {
        if (!raw) continue;
        try {
            hosts.add(new URL(raw).host.toLowerCase());
        } catch {
            // URL mal formada en el entorno: no se confia en ella.
        }
    }
    for (const entry of (env.SITE_TRUSTED_HOSTS || '').split(',')) {
        const host = entry.trim().toLowerCase();
        // Solo host[:puerto], sin esquema ni ruta: una entrada con barras
        // nunca casaria con la cabecera Host y ocultaria un error de config.
        if (/^[a-z0-9.-]+(:\d+)?$/.test(host)) hosts.add(host);
    }
    return hosts;
}

/**
 * Orígenes https de confianza para Better Auth (`trustedOrigins`): sin esto,
 * el login servido desde www (o desde un alias declarado) se rechaza
 * por origen no confiable. Misma fuente que `trustedSiteHosts()`: entorno + canonico,
 * nunca una cabecera sin contrastar. En local se añade el origen de
 * desarrollo para no romper el login en `next dev`.
 */
export function trustedSiteOrigins(
    env: Record<string, string | undefined> = process.env,
): string[] {
    const origins = [...trustedSiteHosts(env)].map((host) => `https://${host}`);
    if (env.NODE_ENV !== 'production') origins.push('http://localhost:3000');
    return origins;
}
