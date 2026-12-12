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
 * Antes `app/layout.tsx` la fijaba a mano a `https://gerarai.duckdns.org`
 * mientras sitemap/robots salian de `siteUrl()`: si el dominio cambia por
 * entorno, los buscadores recibian canonicos de un origen y sitemap de
 * otro. Ahora sale de la misma fuente, con un unico suelo: en produccion
 * sin variables de entorno, el dominio publico conocido en vez de
 * localhost (un canonico a localhost desindexa la landing).
 */
export function metadataBaseUrl(
    env: Record<string, string | undefined> = process.env,
): string {
    const base = siteUrl(env);
    if (env.NODE_ENV === 'production' && /^https?:\/\/localhost(:\d+)?$/.test(base)) {
        return 'https://gerarai.duckdns.org';
    }
    return base;
}
