import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';

// siteUrl(): origen canónico del sitio. Antes sitemap.xml y robots.txt
// repetían la cadena `process.env.X || 'http://localhost:3000'` y un fichero
// usaba `BETTER_AUTH_URL` pero el otro no: el sitemap apuntaba a una URL y
// robots a otra. El test pincha la precedencia (NEXT_PUBLIC_SITE_URL >
// BETTER_AUTH_URL > localhost) y la normalización de barras finales.

const RAW_ENV = { ...process.env };

async function freshSiteUrl() {
    vi.resetModules();
    const mod = await import('@/lib/config/site');
    return mod.siteUrl;
}

beforeEach(() => {
    vi.unstubAllEnvs();
    delete process.env.NEXT_PUBLIC_SITE_URL;
    delete process.env.BETTER_AUTH_URL;
});

afterEach(() => {
    process.env = { ...RAW_ENV };
});

describe('siteUrl', () => {
    it('prioriza NEXT_PUBLIC_SITE_URL sobre BETTER_AUTH_URL', async () => {
        vi.stubEnv('NEXT_PUBLIC_SITE_URL', 'https://gerarai.duckdns.org');
        vi.stubEnv('BETTER_AUTH_URL', 'https://auth.ejemplo.com');
        const siteUrl = await freshSiteUrl();
        expect(siteUrl()).toBe('https://gerarai.duckdns.org');
    });

    it('cae a BETTER_AUTH_URL si no hay NEXT_PUBLIC_SITE_URL', async () => {
        vi.stubEnv('BETTER_AUTH_URL', 'https://auth.ejemplo.com');
        const siteUrl = await freshSiteUrl();
        expect(siteUrl()).toBe('https://auth.ejemplo.com');
    });

    it('cae a localhost sin ninguna variable', async () => {
        const siteUrl = await freshSiteUrl();
        expect(siteUrl()).toBe('http://localhost:3000');
    });

    it('quita la barra final para que las rutas no salgan con //', async () => {
        vi.stubEnv('NEXT_PUBLIC_SITE_URL', 'https://gerarai.duckdns.org/');
        const siteUrl = await freshSiteUrl();
        expect(siteUrl()).toBe('https://gerarai.duckdns.org');
    });

    it('quita varias barras finales', async () => {
        vi.stubEnv('NEXT_PUBLIC_SITE_URL', 'https://gerarai.duckdns.org///');
        const siteUrl = await freshSiteUrl();
        expect(siteUrl()).toBe('https://gerarai.duckdns.org');
    });
});

describe('trustedSiteHosts (migracion de dominio)', () => {
    async function freshTrusted() {
        vi.resetModules();
        const mod = await import('@/lib/config/site');
        return mod.trustedSiteHosts;
    }

    it('sin entorno solo confia en el legacy DuckDNS', async () => {
        const trustedSiteHosts = await freshTrusted();
        expect([...trustedSiteHosts({})]).toEqual(['gerarai.duckdns.org']);
    });

    it('incluye el host del dominio propio y el legacy en transicion', async () => {
        const trustedSiteHosts = await freshTrusted();
        const hosts = trustedSiteHosts({
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            SITE_TRUSTED_HOSTS: 'www.gerarai.es, gerarai.duckdns.org',
        });
        expect(hosts.has('gerarai.es')).toBe(true);
        expect(hosts.has('www.gerarai.es')).toBe(true);
        expect(hosts.has('gerarai.duckdns.org')).toBe(true);
        expect(hosts.has('evil.example')).toBe(false);
    });

    it('descarta entradas con esquema o ruta y URLs mal formadas', async () => {
        const trustedSiteHosts = await freshTrusted();
        const hosts = trustedSiteHosts({
            NEXT_PUBLIC_SITE_URL: 'no-es-url',
            SITE_TRUSTED_HOSTS: 'https://gerarai.es/x,gerarai.es',
        });
        expect(hosts.has('gerarai.es')).toBe(true);
        expect([...hosts].some((h) => h.includes('/'))).toBe(false);
    });
});

describe('trustedSiteOrigins (Better Auth, convivencia de dominios)', () => {
    it('incluye apex, www y legacy como origenes https', async () => {
        vi.resetModules();
        const mod = await import('@/lib/config/site');
        const origins = mod.trustedSiteOrigins({
            NODE_ENV: 'production',
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_URL: 'https://gerarai.es',
            SITE_TRUSTED_HOSTS: 'gerarai.es,www.gerarai.es,gerarai.duckdns.org',
        });
        expect(origins).toContain('https://gerarai.es');
        expect(origins).toContain('https://www.gerarai.es');
        expect(origins).toContain('https://gerarai.duckdns.org');
        expect(origins).not.toContain('http://localhost:3000');
    });
});
