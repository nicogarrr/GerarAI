'use client';

import { useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { createPortal } from 'react-dom';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import { Menu, X } from 'lucide-react';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import { useT } from '@/lib/i18n/client';
import { useNativeNavDrawer } from '@/hooks/useNativeNavDrawer';

export interface PublicNavLinkItem {
    href: string;
    label: string;
}

/**
 * Navegacion movil del header PUBLICO. Antes la lista de paginas (Metodologia,
 * Ayuda) ocupaba una segunda fila permanente del header sticky por
 * debajo de lg (`public-header-inner` en columna), robando viewport al
 * contenido en cada pagina publica. Ahora el header es una sola fila en todos
 * los viewports y esos enlaces viven en un drawer con hamburger (>=44px).
 *
 * Misma disciplina que MobileNav (portal a document.body por el backdrop-blur
 * del header; modal nativo con showModal para aislamiento, foco y Escape,
 * sin trap manual ni cambios en overflow del body), sin buscador ni
 * sesion porque el header publico no tiene ninguno. El breakpoint `lg` coincide con `.public-nav` y deja sitio a la
 * cabecera aun con insets laterales de un telefono en horizontal.
 */
export default function PublicMobileNav({ links, cta, languageSwitch }: { links: PublicNavLinkItem[]; cta?: PublicNavLinkItem; languageSwitch?: React.ReactNode }) {
    const t = useT();
    const [open, setOpen] = useState(false);
    const pathname = usePathname();
    // Al cambiar de ruta el menu nunca sobrevive a la navegacion, aunque
    // el cierre del enlace se perdiera en la transicion.
    useEffect(() => { setOpen(false); }, [pathname]);
    const triggerRef = useRef<HTMLButtonElement>(null);
    const closeButtonRef = useRef<HTMLButtonElement>(null);
    const dialogRef = useRef<HTMLDialogElement>(null);

    // Native close events sync React state; the shared hook also handles md
    // resize and progressive backdrop dismissal without a body scroll lock.
    useNativeNavDrawer({
        active: open, onClose: () => setOpen(false), dialogRef, closeButtonRef, triggerRef,
        desktopQuery: '(min-width: 64rem)', // Tailwind lg, como .public-nav.
    });

    // Cierre sincrono en React (ver MobileNavDrawer): no depender solo
    // del evento nativo 'close', que el navegador encola como tarea.
    const close = () => {
        dialogRef.current?.close();
        setOpen(false);
    };

    return (
        <>
            <button
                type="button"
                ref={triggerRef}
                onClick={() => setOpen((value) => !value)}
                aria-label={t('shell.publicNav.openMenu')}
                aria-expanded={open}
                aria-controls="public-mobile-nav-drawer"
                className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-chrome-ink transition-colors hover:bg-theme-separator/50 hover:text-ink-maximum lg:hidden"
            >
                <Menu className="h-6 w-6" aria-hidden="true" />
            </button>

            {/* Portal a document.body: el header usa backdrop-blur, que convierte
                position:fixed de los descendientes en relativo al header (ver
                MobileNav). */}
            {open &&
                createPortal(
                    <dialog
                        ref={dialogRef}
                        id="public-mobile-nav-drawer"
                        aria-labelledby="public-mobile-nav-title"
                        className="fixed left-auto right-[var(--safe-right)] top-0 z-[60] m-0 open:flex h-full max-h-dvh w-[85vw] max-w-xs flex-col border-l border-theme-separator/50 bg-surface-0 p-0 pt-[var(--safe-top)] pb-[env(safe-area-inset-bottom)] text-chrome-ink shadow-2xl lg:hidden [&:modal]:overscroll-contain backdrop:bg-black/60 backdrop:backdrop-blur-sm backdrop:overscroll-contain backdrop:overflow-hidden"
                    >
                        <h2 id="public-mobile-nav-title" className="sr-only">{t('shell.publicNav.menuTitle')}</h2>
                        <div className="flex min-h-16 items-center justify-between gap-2 border-b border-theme-separator/50 px-4 py-3">
                            <GerarAIWordmark />
                            <button
                                type="button"
                                ref={closeButtonRef}
                                onClick={close}
                                aria-label={t('shell.publicNav.closeMenu')}
                                className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-chrome-ink transition-colors hover:bg-theme-separator/50 hover:text-ink-maximum"
                            >
                                <X className="h-6 w-6" aria-hidden="true" />
                            </button>
                        </div>

                        {/* El cierre va en cada enlace, no en el <nav> (ver
                            MobileNav). */}
                        <nav
                            className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-3"
                            aria-label={t('shell.publicNav.pagesAria')}
                            onClick={(event) => {
                                if ((event.target as HTMLElement).closest('a[href]')) close();
                            }}
                        >
                            {/* La CTA de registro viaja aqui cuando no cabe en
                                la fila (<640px): ocultarla sin copia seria
                                perderla en los moviles mas estrechos. */}
                            {cta ? (
                                <LocaleBoundaryLink
                                    href={cta.href}
                                    onClick={close}
                                    className="mb-3 flex min-h-11 items-center justify-center rounded-lg bg-chrome-avatar px-3 text-sm font-semibold text-gray-950 appearance-light:text-primary-foreground transition-colors hover:bg-nav-active appearance-light:hover:bg-action-strong-hover sm:hidden"
                                >
                                    {cta.label}
                                </LocaleBoundaryLink>
                            ) : null}
                            <ul className="flex flex-col gap-1">
                                {links.map((link) => (
                                    <li key={link.href}>
                                        <LocaleBoundaryLink
                                            href={link.href}
                                            className="flex min-h-11 items-center rounded-lg px-3 text-sm font-medium text-chrome-ink transition-colors hover:bg-theme-separator/30 hover:text-ink-maximum"
                                        >
                                            {link.label}
                                        </LocaleBoundaryLink>
                                    </li>
                                ))}
                            </ul>
                            {languageSwitch ? (
                                <div className="mt-3 border-t border-theme-separator/50 px-3 pt-3">{languageSwitch}</div>
                            ) : null}
                        </nav>
                    </dialog>,
                    document.body,
                )}
        </>
    );
}
