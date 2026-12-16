'use client';

import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from 'react';

import { usePathname } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { isStandalone } from '@/lib/pwa/platform';
import { useIsNotFound } from '@/lib/ui/not-found-signal';

// Evento no estandarizado de Chromium (Chrome, Edge, Android). Safari/iOS y
// Firefox no lo emiten: allí la instalación se explica en Ajustes > Seguridad
// (InstallApp), este banner no sale.
type BeforeInstallPromptEvent = Event & {
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

const DISMISS_KEY = 'pwa-install-dismissed-at';

/**
 * Rutas públicas y de acceso: el aviso de instalación no sale ahí. Quien
 * entra a iniciar sesión, leer la ayuda o seguir un recorrido no debe
 * encontrarse un banner de instalación; la oferta vive dentro de la app.
 */
const SUPPRESSED_PATHS: ReadonlySet<string> = new Set([
    '/', '/sign-in', '/sign-up', '/forgot-password', '/reset-password',
    '/cuenta-pendiente', '/help', '/metodologia', '/privacidad',
    '/terminos', '/cookies', '/estado', '/precios', '/en', '/demo', '/developers', '/ejemplo',
    '/comunidad-de-tesis',
]);

export function isInstallBannerSuppressedPath(pathname: string | null): boolean {
    if (!pathname) return true;
    const path = pathname.replace(/\/+$/, '') || '/';
    return SUPPRESSED_PATHS.has(path) || path.startsWith('/empresa/') || path.startsWith('/help/')
        || path.startsWith('/t/') || path.startsWith('/l/');
}
const DISMISS_MS = 14 * 24 * 60 * 60 * 1000;

/** El «ahora no» se recuerda 14 días: el banner es discreto, no insistente. */
function dismissedRecently(now: number): boolean {
    try {
        const raw = window.localStorage.getItem(DISMISS_KEY);
        if (!raw) return false;
        const at = Number(raw);
        return Number.isFinite(at) && now - at < DISMISS_MS;
    } catch {
        // Modo privado o storage capado: no insistir tampoco.
        return true;
    }
}

/**
 * Banner discreto de instalación (PWA fase 1): aparece una sola vez cuando el
 * navegador declara la app instalable (beforeinstallprompt), se descarta con
 * «Ahora no» (recordado 14 días) y no sale nunca con la app ya instalada.
 */
export default function InstallPromptBanner() {
    const t = useT();
    const pathname = usePathname();
    const suppressed = isInstallBannerSuppressedPath(pathname);
    // La 404 publica su señal reactiva (NotFoundMarker): usePathname informa
    // de la ruta desconocida, que no está en SUPPRESSED_PATHS, y el aviso
    // salía sobre la página de error; con un atributo leído en render el
    // banner YA VISIBLE no se enteraba al llegar a la 404 (revisión QA).
    const notFound = useIsNotFound();
    const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
    const [visible, setVisible] = useState(false);

    const bannerRef = useRef<HTMLDivElement>(null);
    const previousFocus = useRef<HTMLElement | null>(null);
    const offerHasFocus = useRef(false);
    const dismissedThisSession = useRef(false);

    useEffect(() => {
        // Sin medición fiable no interceptamos la oferta nativa del navegador.
        if (typeof ResizeObserver === 'undefined' || isStandalone() || dismissedRecently(Date.now())) return;
        const onPrompt = (event: Event) => {
            event.preventDefault();
            if (dismissedThisSession.current || notFound) return;
            setDeferred(event as BeforeInstallPromptEvent);
            setVisible(true);
        };
        const onInstalled = () => {
            setDeferred(null);
            setVisible(false);
        };
        // Una instalación desde el menú del navegador invalida la oferta
        // pendiente aunque el banner esté oculto en una página pública.
        if (!suppressed) window.addEventListener('beforeinstallprompt', onPrompt);
        window.addEventListener('appinstalled', onInstalled);
        return () => {
            window.removeEventListener('beforeinstallprompt', onPrompt);
            window.removeEventListener('appinstalled', onInstalled);
        };
    }, [suppressed, notFound]);

    useLayoutEffect(() => {
        const banner = bannerRef.current;
        if (!banner || typeof ResizeObserver === 'undefined') return;
        const root = document.documentElement;
        let frame = 0;
        const revealCoveredFocus = () => {
            const focused = document.activeElement;
            if (!(focused instanceof HTMLElement) || !focused.matches('.app-content :focus-visible')) return;
            if (!banner.hasAttribute('data-pwa-install-ready')) return;
            const offer = banner.getBoundingClientRect();
            const control = focused.getBoundingClientRect();
            if (offer.height && control.right > offer.left && control.left < offer.right
                && control.bottom + 8 > offer.top && control.top < offer.bottom) {
                focused.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
            }
        };
        const checkFocus = () => {
            cancelAnimationFrame(frame);
            frame = requestAnimationFrame(revealCoveredFocus);
        };
        const reserveClearance = () => {
            // En móvil la tarjeta está en el flujo, después del contenido.
            // Solo la oferta fija de escritorio necesita reservar hueco.
            if (window.getComputedStyle(banner).position !== 'fixed') {
                banner.removeAttribute('data-pwa-install-ready');
                root.style.removeProperty('--pwa-install-clearance');
                return;
            }
            const rect = banner.getBoundingClientRect();
            if (!rect.height) {
                banner.removeAttribute('data-pwa-install-ready');
                root.style.removeProperty('--pwa-install-clearance');
                if (offerHasFocus.current && (document.activeElement === document.body || banner.contains(document.activeElement))) {
                    offerHasFocus.current = false;
                    if (previousFocus.current?.isConnected) previousFocus.current.focus();
                }
                return;
            }
            banner.setAttribute('data-pwa-install-ready', '');
            const clearance = `calc(${Math.ceil(root.clientHeight - rect.top)}px + 0.75rem)`;
            root.style.setProperty('--pwa-install-clearance', clearance);
            checkFocus();
        };
        reserveClearance();
        const observer = new ResizeObserver(reserveClearance);
        observer.observe(banner, { box: 'border-box' });
        window.addEventListener('resize', reserveClearance);
        document.addEventListener('focusin', checkFocus);
        return () => {
            cancelAnimationFrame(frame);
            observer.disconnect();
            window.removeEventListener('resize', reserveClearance);
            document.removeEventListener('focusin', checkFocus);
            root.style.removeProperty('--pwa-install-clearance');
        };
    }, [suppressed, visible, notFound]);

    function dismiss(event: MouseEvent<HTMLButtonElement>) {
        dismissedThisSession.current = true;
        try {
            window.localStorage.setItem(DISMISS_KEY, String(Date.now()));
        } catch {
            // Sin storage no se puede recordar: se oculta solo en esta sesión.
        }
        if (event.detail === 0 && previousFocus.current?.isConnected) previousFocus.current.focus();
        setDeferred(null);
        setVisible(false);
    }

    async function install() {
        if (!deferred) return;
        await deferred.prompt();
        const choice = await deferred.userChoice;
        // Cerrar el diálogo nativo sin instalar cuenta como «Ahora no»:
        // sin esta memoria el banner reaparecía en la siguiente carga
        // aunque el usuario ya lo hubiera cerrado (QA 2026-12-16).
        if (choice.outcome === 'dismissed') {
            dismissedThisSession.current = true;
            try {
                window.localStorage.setItem(DISMISS_KEY, String(Date.now()));
            } catch {
                // Sin storage no se puede recordar: se oculta solo en esta sesión.
            }
        }
        // El navegador solo deja usar el evento una vez.
        setDeferred(null);
        setVisible(false);
    }

    if (suppressed || !visible || notFound) return null;

    return (
        <div
            ref={bannerRef}
            data-pwa-install-banner
            onFocus={(event) => {
                offerHasFocus.current = true;
                const previous = event.relatedTarget;
                if (!event.currentTarget.contains(previous)) {
                    previousFocus.current = previous instanceof HTMLElement ? previous : null;
                }
            }}
            onBlur={(event) => {
                // Al ocultarse con CSS, Chromium puede emitir blur sin un
                // destino. Dejamos que la medición devuelva ese foco perdido.
                if (!event.currentTarget.contains(event.relatedTarget)
                    && (event.relatedTarget || event.currentTarget.getBoundingClientRect().height)) {
                    offerHasFocus.current = false;
                }
            }}
            role="region"
            aria-label={t('ui.pwa.bannerAria')}
            className="mb-[var(--bottom-nav-clearance)] rounded-lg border border-gray-700 bg-surface-1 p-4 ml-[calc(var(--shell-gutter)+env(safe-area-inset-left))] mr-[calc(var(--shell-gutter)+env(safe-area-inset-right))] md:fixed md:bottom-[calc(1.5rem+env(safe-area-inset-bottom))] md:right-[calc(1.5rem+env(safe-area-inset-right))] md:z-50 md:m-0 md:max-w-sm md:shadow-lg md:shadow-black/40"
        >
            <p className="text-sm text-gray-300">{t('ui.pwa.bannerText')}</p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
                <button
                    type="button"
                    onClick={install}
                    className="inline-flex min-h-11 min-w-11 items-center rounded-lg bg-teal-500 px-4 py-1.5 text-sm font-semibold text-black hover:bg-teal-400"
                >
                    {t('ui.pwa.bannerInstall')}
                </button>
                <button
                    type="button"
                    onClick={dismiss}
                    className="inline-flex min-h-11 min-w-11 items-center rounded-lg border border-gray-700 px-4 py-1.5 text-sm text-gray-300 hover:border-gray-500 hover:text-gray-100"
                >
                    {t('ui.pwa.bannerDismiss')}
                </button>
            </div>
        </div>
    );
}
