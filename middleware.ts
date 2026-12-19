import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { REQUESTED_PATH_HEADER, signInUrlFor } from '@/lib/auth/safe-redirect';
import { requiresSession } from '@/lib/auth/session-gate';
import { buildContentSecurityPolicy } from '@/lib/security/csp';
import { MW_START_HEADER } from '@/lib/home/ssr-timing';
import { legacyResearchRedirect } from '@/lib/research/research-views';
import { legacyRedirect } from '@/lib/routing/legacy-redirects';
import { PUBLIC_COMPANY_NOT_FOUND_CONTEXT, PUBLIC_COMPANY_NOT_FOUND_PATH, isUnlistedPublicCompanyPath, publicCompanyCanonicalRedirect } from '@/lib/public/public-companies';
import { isLocale, LOCALE_COOKIE } from '@/lib/i18n/locale';
import { APP_BUILD_SHA_SHORT } from '@/lib/config/brand';

/**
 * Dos responsabilidades por petición, en este orden:
 *
 * 1. CSP con nonce (todas las rutas que casan el `matcher`, públicas o no).
 *    Se genera un nonce aleatorio por petición y se fija la cabecera
 *    `Content-Security-Policy` en la RESPUESTA y en la PETICIÓN reescrita:
 *    Next lee la de la petición durante el render y estampa ese nonce en sus
 *    scripts inline de bootstrap/RSC, así `script-src` ya no necesita
 *    'unsafe-inline' en producción. El nonce también queda en `x-nonce` por
 *    si algún Server Component lo necesita (`headers().get('x-nonce')`).
 *
 * 2. Gating de sesión (solo rutas autenticadas). Primera línea del corte:
 *    sin cookie de sesión, la ruta autenticada ni siquiera empieza a
 *    renderizarse. Lo que NO hace: validar la sesión. En el edge no hay base
 *    de datos, así que aquí solo se comprueba que la cookie existe; la
 *    validez real la sigue comprobando el layout (`requireAuthenticatedUser`)
 *    contra la DB. Una cookie vieja pasa el middleware y el layout la
 *    redirige como hasta ahora.
 *
 * Rutas públicas intactas (ver `lib/auth/session-gate.ts`): landing `/`,
 * `/precios`, `/metodologia`, `/help`, `/sign-in`, `/sign-up`, `/api/*` (cada
 * handler se autentica solo; una redirección rompería los clientes de API) y
 * los estáticos, que ni siquiera entran al middleware (`config.matcher`).
 */

// better-auth fija la cookie de sesión con prefijo __Secure- en HTTPS.
const SESSION_COOKIES = ['better-auth.session_token', '__Secure-better-auth.session_token'] as const;

/**
 * Build que sirve ESTA respuesta, en cabecera. La versión visible sale de
 * una única fuente (lib/config/brand -> components/layout/AppVersion),
 * así que si pie y Ajustes enseñan SHAs distintos hay dos builds
 * sirviendo a la vez (contenedor viejo compartiendo el alias tras un
 * swap). Esta cabecera lo hace detectable desde fuera sin sesión:
 * repetir `curl -sI` sobre cualquier ruta y comparar `x-gerarai-build`;
 * si alterna, sobra un contenedor. Sin SHA horneado (build local) no se
 * inventa: la cabecera no sale.
 */
function stampBuild<T extends NextResponse>(response: T): T {
    if (APP_BUILD_SHA_SHORT) response.headers.set('x-gerarai-build', APP_BUILD_SHA_SHORT);
    return response;
}

export function middleware(request: NextRequest) {
    // Buffer existe en el runtime edge del middleware (polyfill de Next); es
    // la forma documentada por Next para el nonce de la CSP.
    const nonce = Buffer.from(crypto.randomUUID()).toString('base64');
    const csp = buildContentSecurityPolicy(nonce, process.env.NODE_ENV !== 'production');

    const requestHeaders = new Headers(request.headers);
    requestHeaders.set('x-nonce', nonce);
    // Instante en que salio el middleware: el layout mide la cola hasta su arranque
    // (lib/home/ssr-timing.ts). Se sobrescribe siempre; solo viaja en la peticion interna.
    requestHeaders.set(MW_START_HEADER, String(Date.now()));
    requestHeaders.set('Content-Security-Policy', csp);
    // `x-requested-path` conserva la ruta pedida para volver a ella tras el
    // login: con cookie pero sesión caducada, quien redirige al login es el
    // layout (`redirectToSignIn`), y sin esta cabecera no sabría a dónde
    // volver. Se sobrescribe siempre: lo que mande el cliente no llega.
    requestHeaders.set(REQUESTED_PATH_HEADER, `${request.nextUrl.pathname}${request.nextUrl.search}`);

    // URLs históricas de la ficha de empresa (?view=thesis, /share-capital…):
    // 307 real, ANTES de renderizar. En page.tsx el redirect() saltaba con la
    // carcasa de loading.tsx ya enviada y React la degradaba a redirección de
    // cliente («Switched to client rendering»): sin JS la ficha se quedaba en
    // «Cargando…» para siempre (E2E de hidratación, 30-oct-2026).
    // Rutas históricas: 308 aquí y no en `redirects()` de next.config.ts,
    // que Next responde antes del middleware y sin cabeceras de seguridad
    // (sin HSTS ni CSP, medido en producción 2026-12-13). Ver
    // lib/routing/legacy-redirects.ts.
    const legacyTarget = legacyRedirect(request.nextUrl.pathname, request.nextUrl.search, request.method);
    if (legacyTarget) {
        const redirect = NextResponse.redirect(new URL(legacyTarget, request.url), 308);
        redirect.headers.set('Content-Security-Policy', csp);
        return stampBuild(redirect);
    }

    // /demo es el ejemplo inglés canónico sin preferencia previa. Si el
    // lector eligió ES, servimos /ejemplo sin cambiar la cookie. Los enlaces
    // ingleses solicitan ?lang=en explícitamente, incluso con cookie ES.
    if (request.nextUrl.pathname === '/demo' && (request.method === 'GET' || request.method === 'HEAD')) {
        const queryLocale = request.nextUrl.searchParams.get('lang');
        const locale = isLocale(queryLocale) ? queryLocale : request.cookies.get(LOCALE_COOKIE)?.value;
        if (locale === 'es') {
            const target = request.nextUrl.clone();
            target.pathname = '/ejemplo';
            const redirect = NextResponse.redirect(target, 307);
            redirect.headers.set('Cache-Control', 'private, no-store');
            redirect.headers.set('Content-Security-Policy', csp);
            return stampBuild(redirect);
        }
    }

    // Ficha pública con ticker no canónico (/empresa/msft): 308 a
    // /empresa/MSFT antes de renderizar; la forma en minúsculas servía
    // la misma página con 200 (duplicado indexable, retest 2026-12-15).
    const companyTarget = publicCompanyCanonicalRedirect(request.nextUrl.pathname);
    if (companyTarget) {
        const redirect = NextResponse.redirect(
            new URL(`${companyTarget}${request.nextUrl.search}`, request.url),
            308,
        );
        redirect.headers.set('Content-Security-Policy', csp);
        return stampBuild(redirect);
    }

    // El notFound() del segmento dinámico devolvía 404 con el contenido
    // solo en el flujo RSC: sin JS la ficha quedaba en blanco. Reescribe
    // al 404 real de Next antes de renderizar, sin cambiar la URL visible.
    if ((request.method === 'GET' || request.method === 'HEAD') && isUnlistedPublicCompanyPath(request.nextUrl.pathname)) {
        const target = new URL(PUBLIC_COMPANY_NOT_FOUND_PATH, request.url);
        target.searchParams.set('context', PUBLIC_COMPANY_NOT_FOUND_CONTEXT);
        const language = request.nextUrl.searchParams.get('lang');
        if (isLocale(language)) target.searchParams.set('lang', language);
        const response = NextResponse.rewrite(target, { request: { headers: requestHeaders } });
        response.headers.set('Content-Security-Policy', csp);
        return stampBuild(response);
    }

    const researchTarget = legacyResearchRedirect(request.nextUrl.pathname, request.nextUrl.search);
    if (researchTarget) {
        const redirect = NextResponse.redirect(new URL(researchTarget, request.url), 307);
        redirect.headers.set('Content-Security-Policy', csp);
        return stampBuild(redirect);
    }

    // Bypass de los tests de navegador: mismas tres condiciones que
    // lib/auth/require-user.ts (las tres juntas, siempre).
    const e2eBypass =
        process.env.E2E_AUTH_BYPASS === '1' &&
        process.env.NODE_ENV !== 'production' &&
        process.env.APP_ENV === 'test';

    if (!e2eBypass && requiresSession(request.nextUrl.pathname)) {
        const hasSessionCookie = SESSION_COOKIES.some((name) => Boolean(request.cookies.get(name)?.value));
        if (!hasSessionCookie) {
            // `?next=` conserva la ruta pedida para volver a ella tras el login.
            const redirect = NextResponse.redirect(signInUrlFor(request.url));
            redirect.headers.set('Content-Security-Policy', csp);
            return stampBuild(redirect);
        }
    }

    const response = NextResponse.next({ request: { headers: requestHeaders } });
    response.headers.set('Content-Security-Policy', csp);
    return stampBuild(response);
}

export const config = {
    // Todo menos los estáticos puros: la CSP con nonce aplica también a la
    // landing, las páginas públicas y `/api/*`; el gating de sesión decide
    // por ruta en `requiresSession`. Los ficheros de `public/` (assets,
    // investors, landing) y los de metadata no necesitan CSP ni middleware.
    // `investors` se acota a ficheros con extensión (las fotos de
    // public/investors): `/investors/<slug>` sin extensión es el enlace
    // histórico que legacy-redirects lleva a `/inversores/<slug>`, y con
    // la exclusión amplia nunca llegaba al middleware y daba 404.
    matcher: [
        '/((?!_next/static|_next/image|favicon.ico|sw.js|manifest.webmanifest|robots.txt|sitemap.xml|assets|investors/[^/]*[.][^/]*|landing).*)',
    ],
};
