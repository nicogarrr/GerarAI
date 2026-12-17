/**
 * Guard: existe un middleware de sesión y no rompe lo público ni el login.
 *
 * Antes el único corte era el layout de (root): la página autenticada
 * arrancaba su render/data fetching sin sesión. El middleware exige cookie
 * de sesión en las rutas autenticadas, respeta las públicas, las de auth y
 * el bypass E2E (mismas tres condiciones que lib/auth/require-user.ts).
 *
 * Ejecución: node --experimental-strip-types --test scripts/middleware-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
// @ts-expect-error -- node --test (--experimental-strip-types) exige la extension .ts
// en runtime; tsc la prohibe (TS5097). El supresor vive solo en este test.
import { requiresSession } from '../lib/auth/session-gate.ts';
// @ts-expect-error -- mismo motivo que arriba: extensión .ts en runtime.
import { legacyRedirect } from '../lib/routing/legacy-redirects.ts';

describe('middleware de sesión', () => {
    it('existe en la raíz del repo', () => {
        assert.ok(existsSync('middleware.ts'), 'falta middleware.ts en la raíz');
    });
    const mw = readFileSync('middleware.ts', 'utf8');

    it('exige cookie de sesión (normal y __Secure-) y redirige a /sign-in', () => {
        assert.match(mw, /better-auth\.session_token/);
        assert.match(mw, /__Secure-better-auth\.session_token/);
        assert.match(mw, /NextResponse\.redirect\(signInUrlFor\(request\.url\)\)/);
    });

    it('respeta el bypass E2E con las tres condiciones de require-user', () => {
        assert.match(mw, /process\.env\.E2E_AUTH_BYPASS === '1'/);
        assert.match(mw, /process\.env\.NODE_ENV !== 'production'/);
        assert.match(mw, /process\.env\.APP_ENV === 'test'/);
    });

    it('el matcher solo excluye estáticos (la CSP con nonce aplica a todo lo demás)', () => {
        const matcher = mw.match(/matcher:\s*\[\s*'([^']+)'/)?.[1];
        assert.ok(matcher, 'config.matcher no encontrado');
        for (const pub of ['_next/static', '_next/image', 'favicon.ico', 'sw.js', 'manifest.webmanifest', 'robots.txt', 'sitemap.xml', 'assets', 'investors', 'landing']) {
            assert.ok(matcher.includes(pub), `el matcher debe excluir ${pub}`);
        }
        // La exclusión es un negative lookahead tras '/(': si se pierde el
        // formato, el matcher deja de excluir y los estáticos pasan por el
        // middleware.
        assert.match(matcher, /^\/\(\(\?!/);
        // Las páginas públicas y la API ya NO se excluyen en el matcher: la
        // CSP también las cubre; la sesión la decide requiresSession.
        for (const notExcluded of ['api', 'sign-in', 'metodologia', 'help']) {
            assert.ok(!matcher.includes(notExcluded), `el matcher ya no excluye ${notExcluded}`);
        }
    });

    it('los estáticos no pasan por el middleware y el resto sí (simulación del matcher)', () => {
        const matcher = mw.match(/matcher:\s*\[\s*'([^']+)'/)?.[1] ?? '';
        const re = new RegExp('^' + matcher + '$');
        for (const stat of ['/robots.txt', '/sw.js', '/manifest.webmanifest', '/sitemap.xml', '/favicon.ico', '/assets/icons/icon-192.png', '/investors/buffett.jpg', '/landing/ficha-movil.png']) {
            assert.equal(re.test(stat), false, `${stat} debe quedar fuera del middleware`);
        }
        // '/investors/<slug>' y '/companies/<ticker>' son enlaces históricos
        // que legacy-redirects lleva a la ficha real: deben llegar al
        // middleware, no quedar excluidos como si fueran fotos públicas.
        for (const covered of ['/', '/sign-in', '/metodologia', '/help', '/api/auth/session', '/inicio', '/research/AAPL', '/investors/warren-buffett', '/companies/AAPL', '/strategy-lab']) {
            assert.equal(re.test(covered), true, `${covered} debe pasar por el middleware (CSP)`);
        }
    });

    it('la decisión de sesión respeta lo público y protege lo autenticado (requiresSession real)', () => {
        for (const pub of ['/', '/precios', '/sign-in', '/sign-up', '/cuenta-pendiente', '/forgot-password', '/reset-password', '/metodologia', '/help', '/privacidad', '/terminos', '/cookies', '/estado', '/api/auth/session', '/api/health', '/t/gts_token']) {
            assert.equal(requiresSession(pub), false, `${pub} debe quedar pública`);
        }
        for (const priv of ['/inicio', '/taxes', '/insider', '/research/AAPL', '/propicks', '/portfolio']) {
            assert.equal(requiresSession(priv), true, `${priv} debe quedar protegida`);
        }
    });

    it('/t/ abre solo enlaces de tesis: casi-coincidencias siguen protegidas (#6282)', () => {
        // El prefijo '/t/' es deliberado: el token de la URL es la única
        // credencial. Pero cualquier parecido sin la barra o fuera del
        // prefijo exacto NO es un enlace público y exige sesión.
        for (const pub of ['/t/gts_abc', '/t/gts_' + 'a'.repeat(24)]) {
            assert.equal(requiresSession(pub), false, `${pub} debe quedar pública`);
        }
        for (const priv of ['/track-record', '/taxes', '/research/AAPL/tesis']) {
            assert.equal(requiresSession(priv), true, `${priv} no es un enlace /t/ y debe exigir sesión`);
        }
        // /t sin token y /tesis no existen como página: son 404 real, no
        // páginas privadas (antes redirigían a /sign-in con 307).
        for (const missing of ['/t', '/tesis', '/ruta-que-no-existe-xyz123', '/movers']) {
            assert.equal(requiresSession(missing), false, `${missing} no existe (o es legacy) y no debe exigir sesión`);
        }
        // Lista compartida pública /l/<token>: mismo trato que /t/.
        assert.equal(requiresSession('/l/token-de-lista'), false, '/l/<token> debe quedar pública');
    });
});

describe('redirects de rutas históricas (auditoría 2026-12-14)', () => {
    it('las cinco URL en inglés aterrizan en su página en español, no en 404', () => {
        assert.equal(legacyRedirect('/13f'), '/ownership');
        assert.equal(legacyRedirect('/themes'), '/temas');
        assert.equal(legacyRedirect('/bottlenecks'), '/cuellos');
        assert.equal(legacyRedirect('/crypto'), '/cripto');
        assert.equal(legacyRedirect('/screener/filtros'), '/screener?tab=filtros');
    });

    it('los destinos existen y exigen sesión como cualquier página de la app', () => {
        for (const dest of ['/ownership', '/temas', '/cuellos', '/cripto', '/screener']) {
            assert.equal(requiresSession(dest), true, `${dest} debe ser ruta conocida protegida`);
        }
    });

    it('sign-in queda público y su alias /login redirige a él', () => {
        assert.equal(requiresSession('/sign-in'), false);
        assert.equal(legacyRedirect('/login'), '/sign-in');
        assert.equal(legacyRedirect('/sign-in'), null, 'sign-in no redirige a sí mismo');
    });

    it('descubrimiento API/MCP: alias previsibles a la canónica, sin abrir sesión', () => {
        // Antes /openapi.json, /docs, /mcp y compañía eran 404 aunque el
        // contrato canónico existía; el alias no debe exigir sesión (el
        // middleware redirige antes del gating) ni redirigir la canónica.
        assert.equal(legacyRedirect('/openapi.json'), '/api/v1/openapi.json?format=raw');
        assert.equal(legacyRedirect('/api/openapi.json'), '/api/v1/openapi.json?format=raw');
        assert.equal(legacyRedirect('/api/docs'), '/developers');
        assert.equal(legacyRedirect('/docs'), '/developers');
        assert.equal(legacyRedirect('/.well-known/mcp'), '/.well-known/mcp.json');
        assert.equal(legacyRedirect('/mcp'), '/.well-known/mcp.json');
        assert.equal(legacyRedirect('/mcp', '', 'POST'), '/api/mcp');
        assert.equal(legacyRedirect('/developers'), null);
        assert.equal(legacyRedirect('/api/mcp', '', 'POST'), null);
        assert.equal(requiresSession('/developers'), false);
        assert.equal(requiresSession('/.well-known/mcp.json'), false);
    });
});
