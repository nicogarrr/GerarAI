// @vitest-environment node
import { NextRequest } from 'next/server';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { requiresSession } from '@/lib/auth/session-gate';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { config, middleware } from '@/middleware';

function request(path: string, cookies: Record<string, string> = {}) {
    const req = new NextRequest(new URL(path, 'https://gerarai.test'));
    for (const [name, value] of Object.entries(cookies)) req.cookies.set(name, value);
    return req;
}

/** El matcher de Next es una ruta estilo path-to-regexp; anclada se comporta como aquí. */
const matcher = new RegExp(`^${config.matcher[0]}$`);

describe('middleware de sesión', () => {
    afterEach(() => {
        vi.unstubAllEnvs();
    });

    it('demo con ES guardado redirige temporalmente al ejemplo sin escribir cookies', () => {
        const res = middleware(request('/demo?vista=faq', { gerarai_locale: 'es' }));
        expect(res.status).toBe(307);
        expect(res.headers.get('location')).toBe('https://gerarai.test/ejemplo?vista=faq');
        expect(res.headers.get('cache-control')).toBe('private, no-store');
        expect(res.headers.get('set-cookie')).toBeNull();
        expect(res.headers.get('content-security-policy')).toBeTruthy();
    });

    it('conserva la demo canónica sin preferencia y respeta EN explícito con cookie ES', () => {
        expect(middleware(request('/demo')).headers.get('location')).toBeNull();
        expect(middleware(request('/demo?lang=en', { gerarai_locale: 'es' })).headers.get('location')).toBeNull();
    });

    it('respeta ES explícito sobre cookie EN sin afectar otras páginas', () => {
        const res = middleware(request('/demo?lang=es&vista=faq', { gerarai_locale: 'en' }));
        expect(res.headers.get('location')).toBe('https://gerarai.test/ejemplo?lang=es&vista=faq');
        expect(res.headers.get('set-cookie')).toBeNull();
        expect(middleware(request('/en', { gerarai_locale: 'es' })).headers.get('location')).toBeNull();
        expect(middleware(request('/comunidad-de-tesis', { gerarai_locale: 'es' })).headers.get('location')).toBeNull();
    });

    it('sin cookie de sesión redirige a /sign-in', () => {
        const res = middleware(request('/portfolio'));
        expect(res.status).toBe(307);
        expect(new URL(res.headers.get('location') ?? '').pathname).toBe('/sign-in');
    });

    it.each(['better-auth.session_token', '__Secure-better-auth.session_token'])('con cookie %s deja pasar', (name) => {
        const res = middleware(request('/portfolio', { [name]: 'tok' }));
        expect(res.headers.get('location')).toBeNull();
        expect(res.headers.get('x-middleware-next')).toBe('1');
    });

    it('con cookie anota la ruta pedida para que el layout vuelva a ella si la sesión caducó', () => {
        const res = middleware(request('/research/ASTS?tab=tesis', { 'better-auth.session_token': 'tok' }));
        expect(res.headers.get(`x-middleware-request-${REQUESTED_PATH_HEADER}`)).toBe('/research/ASTS?tab=tesis');
    });

    it('la cabecera de ruta enviada por el cliente se sobrescribe', () => {
        const req = new NextRequest(new URL('/watchlist', 'https://gerarai.test'), {
            headers: { [REQUESTED_PATH_HEADER]: '//evil.example' },
        });
        req.cookies.set('better-auth.session_token', 'tok');
        expect(middleware(req).headers.get(`x-middleware-request-${REQUESTED_PATH_HEADER}`)).toBe('/watchlist');
    });

    it('una cookie vacía no cuenta como sesión', () => {
        const res = middleware(request('/portfolio', { 'better-auth.session_token': '' }));
        expect(new URL(res.headers.get('location') ?? '').pathname).toBe('/sign-in');
    });

    it('bypass E2E solo con las TRES condiciones (como lib/auth/require-user.ts)', () => {
        vi.stubEnv('E2E_AUTH_BYPASS', '1');
        vi.stubEnv('APP_ENV', 'test');
        vi.stubEnv('NODE_ENV', 'test');
        expect(middleware(request('/portfolio')).headers.get('location')).toBeNull();

        vi.stubEnv('NODE_ENV', 'production');
        expect(middleware(request('/portfolio')).headers.get('location')).not.toBeNull();

        vi.stubEnv('NODE_ENV', 'test');
        vi.stubEnv('APP_ENV', 'development');
        expect(middleware(request('/portfolio')).headers.get('location')).not.toBeNull();

        vi.stubEnv('APP_ENV', 'test');
        vi.stubEnv('E2E_AUTH_BYPASS', '0');
        expect(middleware(request('/portfolio')).headers.get('location')).not.toBeNull();
    });

    it.each(['/', '/sign-in', '/sign-up', '/cuenta-pendiente', '/forgot-password', '/metodologia', '/help', '/privacidad', '/terminos', '/api/auth/session'])('la decisión de sesión deja pública %s', (path) => {
        expect(requiresSession(path)).toBe(false);
        expect(middleware(request(path)).headers.get('location')).toBeNull();
    });

    it.each(['/robots.txt', '/sw.js', '/manifest.webmanifest', '/_next/static/chunk.js', '/assets/icons/icon-192.png', '/investors/buffett.jpg', '/landing/ficha-movil.png'])(
        'el matcher deja pública %s',
        (path) => {
            expect(matcher.test(path)).toBe(false);
        },
    );

    it.each(['/cuenta-pendiente?estado=pendiente', '/cuenta-pendiente?estado=rechazada'])(
        'sin cookie de sesión %s pasa (la cuenta pendiente/rechazada nunca tiene sesión)',
        (path) => {
            const res = middleware(request(path));
            expect(res.status).not.toBe(307);
            expect(res.headers.get('location')).toBeNull();
            expect(res.headers.get('x-middleware-next')).toBe('1');
        },
    );

    it.each(['/ruta-que-no-existe', '/tesis', '/l/token-compartido'])('sin cookie %s no redirige al login (404 real o enlace público)', (path) => {
        expect(requiresSession(path)).toBe(false);
        const res = middleware(request(path));
        expect(res.headers.get('location')).toBeNull();
        expect(res.headers.get('x-middleware-next')).toBe('1');
    });

    it.each(['/inicio', '/portfolio', '/research/AAPL', '/taxes', '/insider', '/propicks', '/alerts'])('la decisión de sesión protege %s', (path) => {
        expect(requiresSession(path)).toBe(true);
        expect(matcher.test(path)).toBe(true);
    });

    // 2026-12-14: una URL inventada sin cookie recibía 307 a /sign-in en
    // producción en vez del 404 real. Lo desconocido pasa al enrutador
    // (Next responde app/not-found.tsx con 404), con o sin cookie.
    it.each(['/ruta-que-no-existe-xyz123', '/portfolio/no-existe', '/research/AAPL/no-existe'])(
        'ruta inexistente %s sin cookie NO redirige a /sign-in (404 real)',
        (path) => {
            const res = middleware(request(path));
            expect(res.status).not.toBe(307);
            expect(res.headers.get('location')).toBeNull();
            expect(res.headers.get('x-middleware-next')).toBe('1');
        },
    );

    it('ruta inexistente con cookie tampoco redirige: el 404 es el mismo', () => {
        const res = middleware(request('/ruta-que-no-existe-xyz123', { 'better-auth.session_token': 'tok' }));
        expect(res.headers.get('location')).toBeNull();
        expect(res.headers.get('x-middleware-next')).toBe('1');
    });

    it('las rutas neutras NO fijan idioma: la cookie manda y el defecto sigue siendo español', () => {
        for (const path of ['/', '/precios', '/metodologia', '/help', '/ejemplo']) {
            const res = middleware(request(path));
            expect(res.cookies.get('gerarai_locale')).toBeUndefined();
        }
    });

    it('enlace público de lista compartida /l/<token> pasa sin cookie, como /t/', () => {
        const res = middleware(request('/l/token-de-lista'));
        expect(res.headers.get('location')).toBeNull();
        expect(res.headers.get('x-middleware-next')).toBe('1');
    });
});
