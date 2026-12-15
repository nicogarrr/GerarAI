/**
 * Guard: el login no puede volver a caer con
 * «trustedSiteOrigins is not defined» (2026-12-15, al pasar a gerarai.es).
 *
 * Producción 62d8733c servía un `lib/better-auth/auth.ts` que llamaba a
 * `trustedSiteOrigins()` sin importarlo: `/api/auth/ok` devolvía 500 y
 * nadie podía iniciar sesión, aunque el entorno ya era correcto
 * (BETTER_AUTH_URL=https://gerarai.es y SITE_TRUSTED_HOSTS con apex, www
 * y el legacy DuckDNS). El import y la definición ya están en main; este
 * guard fija las tres piezas para que una regresión salte en test y no
 * en producción:
 *   1. `auth.ts` importa `trustedSiteOrigins` de `@/lib/config/site`.
 *   2. `auth.ts` lo pasa a Better Auth como `trustedOrigins`.
 *   3. Con el entorno de producción, los orígenes de confianza incluyen
 *      https://gerarai.es, https://www.gerarai.es y
 *      https://gerarai.duckdns.org (misma cuenta y BD en los tres hosts).
 *
 * Ejecución: node --experimental-strip-types --test scripts/auth-trusted-origins-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { trustedSiteOrigins } from '../lib/config/site.ts';

const auth = readFileSync('lib/better-auth/auth.ts', 'utf8');

describe('trustedSiteOrigins: import y uso en auth.ts', () => {
    it('auth.ts importa trustedSiteOrigins de @/lib/config/site', () => {
        assert.match(
            auth,
            /import\s*\{\s*trustedSiteOrigins\s*\}\s*from\s*["']@\/lib\/config\/site["']/,
        );
    });

    it('auth.ts lo pasa a Better Auth como trustedOrigins', () => {
        // Forma vigente: sitios propios + orígenes OAuth.
        assert.match(auth, /trustedOrigins: \[\.\.\.trustedSiteOrigins\(\), \.\.\.oauthTrustedOrigins\(\)\]/);
    });
});

describe('trustedSiteOrigins: convivencia de dominios', () => {
    it('con el entorno de producción confía en apex, www y DuckDNS', () => {
        const origins = trustedSiteOrigins({
            NODE_ENV: 'production',
            NEXT_PUBLIC_SITE_URL: 'https://gerarai.es',
            BETTER_AUTH_URL: 'https://gerarai.es',
            SITE_TRUSTED_HOSTS: 'gerarai.es,www.gerarai.es,gerarai.duckdns.org',
        });
        assert.ok(origins.includes('https://gerarai.es'));
        assert.ok(origins.includes('https://www.gerarai.es'));
        assert.ok(origins.includes('https://gerarai.duckdns.org'));
        assert.ok(!origins.includes('http://localhost:3000'));
    });
});
