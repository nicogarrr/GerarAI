'use client';
import { useT } from '@/lib/i18n/client';

import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';
import { Menu } from 'lucide-react';
import { usePathname } from 'next/navigation';
import { consumeEarlyNavOpen } from '@/lib/early-open';

// El drawer (árbol de hubs en acordeón y CTA del cerebro) solo hace falta
// al abrir el menú: importado estático viajaba en el bundle inicial de TODAS
// las rutas. El gatillo hamburguesa queda eager con precarga del chunk en
// pointerdown/focus; el drawer llega al abrir y conserva su gestión de foco,
// Escape, ciclo de Tab y bloqueo de scroll (ver MobileNavDrawer).
const loadMobileNavDrawer = () => import('./MobileNavDrawer');
const MobileNavDrawer = dynamic(loadMobileNavDrawer, { loading: () => null });

/**
 * Navegacion movil: boton hamburger (>=44px) que abre un drawer con el MISMO
 * arbol que el sidebar de escritorio.
 *
 * El breakpoint es `md` en los dos lados a proposito. Antes el trigger era
 * `sm:hidden` y el sidebar `md:flex`, asi que entre 640px y 767px no existia
 * ninguna navegacion por secciones: solo logo, buscador y avatar.
 */
export default function MobileNav() {
    const t = useT();
    const [open, setOpen] = useState(false);
    const triggerRef = useRef<HTMLButtonElement>(null);
    const pathname = usePathname();
    // Al cambiar de ruta el menu nunca sobrevive a la navegacion, aunque
    // el cierre del enlace se perdiera en la transicion. En el montaje
    // pone false (ya lo esta) y la apertura temprana va en microtarea
    // despues de los efectos, asi que no la pisa.
    useEffect(() => { setOpen(false); }, [pathname]);

    // El botón llega en el HTML del servidor, clicable antes de hidratar: el
    // script inline del layout anota ese clic en sessionStorage (lib/early-open)
    // y aquí se consume al montar, abriendo el drawer como pedía el usuario.
    // `data-hydrated` aparta al script en cuanto el onClick ya está vivo, así
    // ninguna apertura se produce dos veces.
    useEffect(() => {
        triggerRef.current?.setAttribute('data-hydrated', '1');
        if (consumeEarlyNavOpen()) {
            void loadMobileNavDrawer();
            queueMicrotask(() => setOpen(true));
        }
    }, []);

    return (
        <>
            <button
                type="button"
                ref={triggerRef}
                // Toggle: si el estado quedara abierto con el dialog ya
                // cerrado, re-pulsar la hamburguesa cierra en vez de
                // no hacer nada (setOpen(true) sobre true).
                onClick={() => setOpen((value) => !value)}
                onPointerDown={() => void loadMobileNavDrawer()}
                onFocus={() => void loadMobileNavDrawer()}
                data-early-open="mobile-nav"
                aria-label={t('shell.nav.openMenu')}
                aria-expanded={open}
                aria-controls="mobile-nav-drawer"
                className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-chrome-ink transition-colors hover:bg-theme-separator/50 hover:text-ink-maximum md:hidden"
            >
                <Menu className="h-6 w-6" aria-hidden="true" />
            </button>

            {open && (
                <MobileNavDrawer
                    onClose={() => setOpen(false)}
                    triggerRef={triggerRef}
                />
            )}
        </>
    );
}
