'use client';
import { openBrain } from '@/lib/brain/open-brain';

import { Suspense, useRef, useState, useCallback, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import NavItems from '@/components/NavItems';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import Link from 'next/link';
import { useT } from '@/lib/i18n/client';
import { ExperienceLevelLink } from '@/components/ui/experience-mode';
import { DialogPortalContainerProvider } from '@/hooks/useDialogPortalContainer';
import { useNativeNavDrawer } from '@/hooks/useNativeNavDrawer';

type Props = {
    onClose: () => void;
    triggerRef: RefObject<HTMLButtonElement | null>;
};

/**
 * Drawer de la navegación móvil: MISMO árbol que el sidebar de escritorio.
 * Carga diferido al abrir el menú (ver MobileNav): su JS no viaja en el
 * bundle inicial de ninguna ruta. El gatillo hamburguesa queda eager.
 *
 * <dialog> NATIVO modal (guía Modern Web Guidance, dialog regla 1): sin
 * role="dialog" ni aria-modal escritos a mano, sin trampa de foco, sin inert
 * y sin bloqueo manual de scroll del body. El aislamiento lo aporta
 * showModal() (ver hooks/useNativeNavDrawer). El fondo es ::backdrop, no un
 * botón absoluto. open:flex respeta el estado cerrado nativo. Sin
 * buscador propio: la lupa de la cabecera ya abre la paleta; repetirla
 * aquí era el buscador duplicado.
 */
export default function MobileNavDrawer({ onClose, triggerRef }: Props) {
    const t = useT();
    const dialogRef = useRef<HTMLDialogElement>(null);
    const closeButtonRef = useRef<HTMLButtonElement>(null);
    const [portalContainer, setPortalContainer] = useState<HTMLDialogElement | null>(null);
    const setDialogRef = useCallback((node: HTMLDialogElement | null) => {
        dialogRef.current = node;
        setPortalContainer(node);
    }, []);
    // Cierre SINCRONO en React, no solo nativo: dialog.close() encola el
    // evento 'close' como tarea y la sincronizacion del estado dependia
    // solo de ese evento. Si se perdia o llegaba tras la navegacion que
    // dispara el enlace pulsado, el drawer quedaba montado (modal) sobre
    // la pagina nueva: el menu movil no cerraba. onClose es idempotente
    // (setOpen(false)); el evento nativo posterior no hace dano.
    const closeDrawer = () => {
        dialogRef.current?.close();
        onClose();
    };
    // showModal al montar, propagación del cierre nativo, cierre por fondo y
    // por breakpoint md+: comportamiento compartido en hooks/useNativeNavDrawer.
    useNativeNavDrawer({ active: true, onClose, dialogRef, closeButtonRef, triggerRef });

    return createPortal(
        <dialog
            ref={setDialogRef}
            id="mobile-nav-drawer"
            aria-labelledby="mobile-nav-title"
            className="fixed left-0 top-0 z-[60] m-0 open:flex h-full max-h-dvh w-[85vw] max-w-xs flex-col border-r border-theme-separator/50 bg-surface-0 p-0 pl-[env(safe-area-inset-left)] pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] text-chrome-ink shadow-2xl md:hidden [&:modal]:overscroll-contain backdrop:bg-black/60 backdrop:backdrop-blur-sm backdrop:overscroll-contain backdrop:overflow-hidden"
        >
            <DialogPortalContainerProvider value={portalContainer}>
                <h2 id="mobile-nav-title" className="sr-only">{t('shell.nav.menuTitle')}</h2>
                <div className="flex min-h-16 items-center justify-between gap-2 border-b border-theme-separator/50 px-4 py-3">
                    <GerarAIWordmark />
                    <button
                        type="button"
                        ref={closeButtonRef}
                        onClick={closeDrawer}
                        aria-label={t('shell.nav.closeMenu')}
                        className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-chrome-ink transition-colors hover:bg-theme-separator/50 hover:text-ink-maximum"
                    >
                        <X className="h-6 w-6" aria-hidden="true" />
                    </button>
                </div>

                {/* El cierre va en cada enlace, no en el <nav>: antes
                    un clic en el titulo de seccion o en el fondo
                    cerraba el menu. */}
                <nav
                    className="flex min-h-0 flex-1 flex-col overflow-hidden"
                    aria-label={t('shell.nav.mobileAria')}
                    onClick={(event) => {
                        if ((event.target as HTMLElement).closest('a[href]')) closeDrawer();
                    }}
                >
                    <button type="button" className="mb-3 flex min-h-11 w-full shrink-0 items-center gap-3 rounded-lg px-3 py-2 text-left text-sm font-medium text-accent-ink hover:bg-surface-2" onClick={() => { closeDrawer(); openBrain(); }}>
                        <BrainGlassesIcon className="h-5 w-5" />{t('brain.name')}
                    </button>
                    {/* Zona desplazable con alto definido: NavItems usa
                        min-h-full + mt-auto para dejar Ayuda abajo a la
                        izquierda sin pegarla a la lista principal. */}
                    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
                        <Suspense fallback={null}><NavItems /></Suspense>
                    </div>
                    {/* Nivel y letra a la vista en móvil: en la cabecera no
                        caben sin sacar la cuenta (HeaderExperienceLevel va
                        oculto bajo sm) y enterrados en Perfil no se
                        encontraban. Mismo selector marcado de Perfil. */}
                    <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-theme-separator/50 px-3 py-3">
                        <ExperienceLevelLink />
                        <Link
                            href="/settings/perfil#letra"
                            className="inline-flex min-h-11 items-center rounded-lg border border-theme-separator/60 px-3 text-sm text-chrome-ink transition-colors hover:border-chrome-level-border/60 hover:text-chrome-level"
                        >
                            {t('settings.textSize.title')}
                        </Link>
                    </div>
                </nav>
            </DialogPortalContainerProvider>
        </dialog>,
        document.body,
    );
}
