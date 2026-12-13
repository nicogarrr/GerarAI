'use client';
import IntentLink from '@/components/layout/IntentLink';
import { usePathname } from 'next/navigation';
import { MOBILE_TAB_ITEMS, isNavHubActive, isNavItemExact } from '@/lib/constants';
import { useT } from '@/lib/i18n/client';

/**
 * Barra inferior del movil: las cinco etapas del recorrido de inversion
 * (Inicio -> Descubrir -> Research -> Watchlist -> Cartera, en
 * MOBILE_TAB_ITEMS), sin Cerebro incrustado.
 *
 * El Cerebro pasa a boton propio en la cabecera movil (HeaderBrainButton),
 * como en escritorio: asi la rejilla vuelve a 5 columnas. Cada pantalla del
 * recorrido enciende su etapa (isNavHubActive: /propicks y /screener
 * encienden Descubrir, /recomendaciones enciende Research), para que en
 * movil siempre se sepa en que etapa se esta. El resto del arbol sigue en
 * el menu hamburguesa.
 */
export default function BottomNav() {
    const pathname = usePathname();
    const t = useT();

    return (
        <nav
            aria-label={t('shell.nav.bottomAria')}
            data-bottom-nav
            className="fixed inset-x-0 bottom-0 z-40 border-t border-gray-800 bg-gray-950/95 pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] backdrop-blur md:hidden"
        >
            <ul className="mx-auto grid max-w-md grid-cols-5">
                {MOBILE_TAB_ITEMS.map((item) => {
                    const active = isNavHubActive(pathname, item.href);
                    return (
                        <li key={item.href}>
                            <IntentLink
                                href={item.href}
                                aria-current={active ? (isNavItemExact(pathname, item.href) ? 'page' : 'true') : undefined}
                                className={`relative flex min-h-14 flex-col items-center justify-center gap-0.5 font-medium transition-colors ${
                                    active
                                        ? 'text-teal-300 before:absolute before:top-0 before:h-0.5 before:w-6 before:rounded-full before:bg-teal-400'
                                        : 'text-gray-500 hover:text-gray-300'
                                }`}
                            >
                                <item.icon aria-hidden="true" className="h-5 w-5" />
                                <span className="text-[11px] font-medium min-[360px]:text-xs">{t(item.labelKey)}</span>
                            </IntentLink>
                        </li>
                    );
                })}
            </ul>
        </nav>
    );
}
