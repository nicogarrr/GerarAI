import { isPublicSignedIn } from "@/lib/auth/public-session";
import { publicSans } from "@/lib/public-fonts";
import { publicEditorial } from "@/lib/public-fonts-editorial";
import type { Metadata } from 'next';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import React from 'react';
import { headers } from 'next/headers';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import PublicShell from '@/components/layout/PublicShell';
import { Button } from '@/components/ui/button';
import { AppVersion } from '@/components/layout/AppVersion';
import PublicMobileNav from '@/components/PublicMobileNav';
import { isPublicSignUpOpen } from '@/lib/config/product';
import PublicLanguageSwitcher from '@/components/layout/PublicLanguageSwitcher';
import { getLocale, getT } from '@/lib/i18n/server';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { publicNavHref, showPublicFooterDisclaimer } from '@/lib/public/public-pages';
import { InfoTip } from '@/components/ui/info-tip';

/**
 * Shell de las paginas publicas: landing, metodologia y ayuda.
 *
 * Es un grupo de rutas aparte de `(root)` porque la exigibilidad cambia:
 * `(root)` exige sesion (`requireAuthenticatedUser`) y por eso un visitante sin
 * cuenta no podia ni leer la metodologia.
 *
 * Aqui la sesion NO expulsa a nadie: un usuario que ya ha entrado debe poder
 * leer la ayuda y la metodologia desde el menu de la app sin que le boten a `/`.
 * Solo cambia el CTA de la cabecera ("Iniciar sesion" <-> "Ir a mi panel").
 */

// `headers()` en la comprobacion de sesion obliga a render dinamico.
export const dynamic = 'force-dynamic';
export const revalidate = 0;

/**
 * La raiz declara `robots: { index: false }` porque la app autenticada es una
 * herramienta privada. Los metadatos anidados reemplazan campos, asi que
 * declarar aqui `robots` devuelve el indice SOLO a este arbol: `/`,
 * `/metodologia` y `/help`. El resto de la app sigue heredando el noindex de
 * `app/layout.tsx`.
 */
export const metadata: Metadata = {
    robots: { index: true, follow: true },
};

const Layout = async ({ children }: { children: React.ReactNode }) => {
    // Mismo criterio que `app/(auth)/layout.tsx`: en los e2e con
    // E2E_AUTH_BYPASS se acepta que no haya sesion real. El `.catch` importa:
    // si Mongo no responde, estas paginas deben seguir leyendose. Una caida de
    // base de datos no puede convertir estas paginas en un 500.
    // Sesión, i18n y cabeceras son independientes: en serie sumaban al
    // TTFB en frío de cada página pública. La sesión además se comparte
    // con la página (getPublicSession memoiza por petición).
    const [signedIn, t, locale, requestHeaders] = await Promise.all([
        isPublicSignedIn(),
        getT(),
        getLocale(),
        headers(),
    ]);
    // La landing (hero), /ejemplo y /precios ya llevan su aviso legal junto
    // al contenido o al CTA: repetirlo en el pie era el segundo aviso de la
    // misma página. En el resto de páginas públicas el pie sigue siendo el
    // único sitio donde va.
    const requestedPath = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
    const showFooterDisclaimer = showPublicFooterDisclaimer(requestedPath);
    // Enlaces a destinos públicos: propagan el idioma visible sin escribir
    // la preferencia. /inicio es privado y conserva la de la cuenta.
    const navHref = (href: string) => publicNavHref(href, locale, requestedPath);
    const navLinks = [
        { href: navHref('/precios'), label: t('landing.nav.pricing') },
        { href: navHref('/metodologia'), label: t('landing.nav.methodology') },
        { href: navHref('/comunidad-de-tesis'), label: t('landing.nav.community') },
        { href: navHref('/help'), label: t('landing.nav.help') },
        // Privacidad/Términos viven solo en el pie: en la cabecera
        // duplicaban el pie y apretaban la fila en móvil.
    ];

    // Pie mínimo (orden de Nicolás 15-dic-2026): fuera Precios/Metodología/
    // Ayuda/Estado/English/Demo/correo, ya están en la cabecera o el menú.
    // Solo quedan los legales y el código fuente (AGPL).
    const footerLinks = [
        { href: navHref('/privacidad'), label: t('landing.nav.privacy') },
        { href: navHref('/terminos'), label: t('landing.nav.terms') },
        { href: navHref('/cookies'), label: t('landing.nav.cookies') },
    ];

    const signUpOpen = isPublicSignUpOpen() && !signedIn;

    return (
        <PublicShell className={`public-shell ${publicSans.className} ${publicEditorial.variable}`} signedIn={signedIn}>
            <a href="#content" className="skip-link">{t('landing.shell.skipLink')}</a>

            <header className="public-header">
                <div className="container">
                    <div className="public-header-inner rounded-2xl sm:rounded-full border border-theme-separator/60 bg-surface-1/80 px-3 min-[360px]:px-4 shadow-lg shadow-black/30 backdrop-blur">
                    {/* A 320px la fila no cabia y el boton del menu salia del fondo
                        (QA 15-dic-2026): el nombre se pliega por debajo de 360px y
                        queda el monograma, manteniendo el objetivo tactil 44x44. */}
                    <LocaleBoundaryLink href={navHref('/')} className="flex min-h-11 min-w-11 shrink-0 items-center justify-center" aria-label={t('landing.shell.wordmarkAria')}>
                        <GerarAIWordmark textClassName="hidden min-[360px]:inline" />
                    </LocaleBoundaryLink>
                    <nav aria-label={t('landing.nav.ariaLabel')} className="public-nav">
                        {navLinks.map((link) => (
                            <LocaleBoundaryLink key={link.href} href={link.href} className="public-nav-link">
                                {link.label}
                            </LocaleBoundaryLink>
                        ))}
                    </nav>
                    <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
                        {/* Selector ES/EN visible (QA 2026-12-16): en móvil
                            vive en el drawer para no romper la fila a 320px. */}
                        <PublicLanguageSwitcher
                            locale={locale}
                            label={t('landing.nav.languageSwitchLabel')}
                            ariaLabel={t('landing.nav.languageSwitchAria')}
                            className="hidden min-h-11 min-w-11 items-center justify-center rounded-lg px-2 text-sm font-semibold text-chrome-ink transition-colors hover:bg-theme-separator/50 hover:text-ink-maximum lg:inline-flex"
                        />
                        {signedIn ? (
                            <Button asChild className="h-11" size="sm">
                                <LocaleBoundaryLink href="/inicio">{t('landing.header.dashboard')}</LocaleBoundaryLink>
                            </Button>
                        ) : (
                            <>
                                <Button asChild className="h-11" size="sm" variant="outline">
                                    <LocaleBoundaryLink href={navHref('/sign-in')}>{t('landing.header.signIn')}</LocaleBoundaryLink>
                                </Button>
                                {signUpOpen ? (
                                    <Button asChild className="h-11 hidden sm:inline-flex" size="sm">
                                        <LocaleBoundaryLink href={navHref('/sign-up')}>{t('landing.header.signUp')}</LocaleBoundaryLink>
                                    </Button>
                                ) : null}
                            </>
                        )}
                        <PublicMobileNav
                            links={navLinks}
                            cta={signUpOpen ? { href: navHref('/sign-up'), label: t('landing.header.signUp') } : undefined}
                            languageSwitch={
                                <PublicLanguageSwitcher
                                    locale={locale}
                                    label={t('landing.nav.languageSwitchLabel')}
                                    ariaLabel={t('landing.nav.languageSwitchAria')}
                                    className="flex min-h-11 items-center rounded-lg px-3 text-sm font-semibold text-chrome-ink transition-colors hover:bg-theme-separator/30 hover:text-ink-maximum"
                                />
                            }
                        />
                    </div>
                    </div>
                </div>
            </header>

            {/* Cada pagina publica declara su unico <main id="content">; el
                layout no añade otro landmark ni envuelve a los hijos. */}
            <div className="public-content">{children}</div>

            <footer className="public-footer">
                <div className="container public-footer-inner">
                    <div className="max-w-sm text-center sm:text-left">
                        <p>
                            <span className="font-medium text-ink-secondary">GerarAI</span>
                            <AppVersion />
                            {showFooterDisclaimer ? <InfoTip label="GerarAI">{t('landing.footer.disclaimer')}</InfoTip> : null}
                        </p>
                    </div>
                    <nav aria-label={t('landing.footer.navAria')} className="flex flex-row flex-wrap items-center justify-center gap-x-4 gap-y-1 sm:justify-end">
                        {footerLinks.map((link) => (
                            <LocaleBoundaryLink key={link.href} href={link.href} className="inline-flex min-h-11 items-center public-footer-link">
                                {link.label}
                            </LocaleBoundaryLink>
                        ))}
                        {/* AGPL-3.0, art. 13: el servicio desplegado en red debe
                            ofrecer el codigo fuente. Enlace visible en el pie de
                            las paginas publicas (auditoria 2026-12-07, G5b). */}
                        <a
                            href="https://github.com/nicogarrr/GerarAI"
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex min-h-11 items-center public-footer-link"
                        >
                            {t('landing.footer.sourceCode')}
                        </a>
                    </nav>
                </div>
            </footer>
        </PublicShell>
    );
};

export default Layout;
