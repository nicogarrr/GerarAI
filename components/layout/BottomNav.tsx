'use client';
import IntentLink from '@/components/layout/IntentLink';
import { usePathname } from 'next/navigation';
import { MOBILE_TAB_ITEMS, isNavHubActive, isNavItemExact } from '@/lib/constants';
import { useT } from '@/lib/i18n/client';
import { useExperienceMode } from '@/components/ui/experience-mode';
import { plainLabelKey } from '@/lib/ui/experience-mode';

/**
 * Barra inferior del movil: las cinco etapas del recorrido de inversion
 * (Inicio -> Explorar -> Investigacion -> Watchlist -> Cartera, en
 * MOBILE_TAB_ITEMS), sin Cerebro incrustado.
 *
 * El Cerebro pasa a boton propio en la cabecera movil (HeaderBrainButton),
 * como en escritorio: asi la rejilla vuelve a 5 columnas. Solo enciende
 * pestaña la pantalla cuyo hub es una de las cinco (isNavHubActive): en
 * Mercados, Estrategia, Comunidad o Alertas ninguna va activa, nunca una falsa
 * (Comunidad no es Explorar ni Estrategia es Cartera). El resto del arbol
 * sigue en el menu hamburguesa.
 *
 * Superficie surface-1 con borde gray-700, no gray-950: el fondo anterior
 * (#050506) era mas oscuro que el de la app (#0a0a0b) y, con el borde
 * gray-800 casi invisible y el inactivo en gray-500, la barra se leia como
 * una caja negra vacia pegada al borde inferior. Mismo lenguaje que el
 * Sidebar: inactivo gray-400 y activo con fondo propio, no solo una rayita.
 * El alto es --bottom-nav-h + safe-area inferior; el contenido reserva
 * --bottom-nav-clearance en el layout, asi que no tapa el final de pagina.
 */
export default function BottomNav() {
    const pathname = usePathname();
    const t = useT();
    // Densidad por nivel (mismo dato, distinta densidad): en Simple el
    // icono crece a 24 px y la etiqueta va en semibold, para acertar y
    // leer sin acercar el movil; el alto de barra (56 px) no cambia, asi
    // la reserva de clearance del layout sigue cuadrando.
    const mode = useExperienceMode();
    const simple = mode === 'principiante';

    return (
        <nav
            aria-label={t('shell.nav.bottomAria')}
            data-bottom-nav
            data-experience-mode={mode}
            className="fixed inset-x-0 bottom-0 z-40 border-t border-gray-700/60 bg-surface-1 shadow-[0_-8px_24px_rgba(0,0,0,0.35)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] md:hidden"
        >
            <ul className="mx-auto grid h-[var(--bottom-nav-h)] max-w-md grid-cols-5">
                {MOBILE_TAB_ITEMS.map((item) => {
                    const active = isNavHubActive(pathname, item.href);
                    return (
                        <li key={item.href} className="min-w-0">
                            <IntentLink
                                href={item.href}
                                aria-label={t(plainLabelKey(item.labelKey, mode))}
                                aria-current={active ? (isNavItemExact(pathname, item.href) ? 'page' : 'true') : undefined}
                                className={`relative flex h-full min-h-14 flex-col items-center justify-center gap-1 px-0.5 font-medium transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-300 active:bg-surface-2 ${
                                    active
                                        ? 'bg-teal-400/10 font-semibold text-teal-300 before:absolute before:top-0 before:h-[3px] before:w-8 before:rounded-full before:bg-teal-400'
                                        : 'text-gray-400 hover:bg-surface-2 hover:text-gray-100'
                                }`}
                            >
                                <item.icon aria-hidden="true" className="h-6 w-6" />
                                {/* Sin recorte: la etiqueta corta («Investigar»,
                                    shortLabelKey) cabe entera en la celda; el
                                    nombre completo va en el aria-label. */}
                                <span className={`max-w-full whitespace-nowrap text-[0.8125rem] leading-tight ${simple ? 'font-semibold' : 'font-medium'}`}>{t(item.shortLabelKey ?? (simple && item.href === '/watchlist' ? 'nav.itemsPlain.watchlistShort' : plainLabelKey(item.labelKey, mode)))}</span>
                            </IntentLink>
                        </li>
                    );
                })}
            </ul>
        </nav>
    );
}
