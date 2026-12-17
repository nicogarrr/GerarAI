'use client';

import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import IntentLink from '@/components/layout/IntentLink';
import { usePathname, useSearchParams } from 'next/navigation';
import { ChevronDown, ChevronsLeft, ChevronsRight, CircleHelp } from 'lucide-react';
import { isNavItemActive, isNavItemExact, navHubForPathname, NAV_SECTIONS, showsNavSectionTitle, type NavItem } from '@/lib/constants';

import { isSidebarToggleShortcut, SIDEBAR_COLLAPSED_COOKIE } from '@/lib/ui/sidebar-preference';
import { useT } from '@/lib/i18n/client';
import { useExperienceMode } from '@/components/ui/experience-mode';
import { plainLabelKey } from '@/lib/ui/experience-mode';

/**
 * Navegacion de escritorio. Complementa a `components/MobileNav.tsx`, que usa
 * el mismo arbol de `NAV_SECTIONS`: los breakpoints son los mismos (`md`) para
 * que entre 640px y 767px no quede ninguna ventana sin navegacion primaria.
 *
 * Alturas y anchuras vienen de --shell-top / --sidebar-w (globals.css). El
 * aside se ancla a `top: --shell-top` con alto `100dvh - --shell-top` (con
 * `h-dvh` a secas el pie quedaba bajo el fold a scroll 0) y la zona pegajosa
 * con `pt`: asi el borde superior nunca queda escondido bajo el header, y lo
 * mismo vale cuando el aviso de "sin conexion" aniade su propia altura.
 */
const NARROW_QUERY = '(max-width: 900px)';
function subscribeNarrow(onChange: () => void) {
    if (typeof window.matchMedia !== 'function') return () => {};
    const query = window.matchMedia(NARROW_QUERY);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
}
const isNarrow = () =>
    typeof window.matchMedia === 'function' && window.matchMedia(NARROW_QUERY).matches;
const isNarrowServer = () => false;

export default function Sidebar({ collapsed: initiallyCollapsed }: { collapsed: boolean }) {
    const pathname = usePathname();
    const search = useSearchParams();
    const t = useT();
    const [preferredCollapsed, setPreferredCollapsed] = useState(initiallyCollapsed);
    // A ≤900px el lateral expandido (240px) dejaba ~560px de contenido y
    // cortaba las barras de pestañas: se pliega a iconos sí o sí, sin
    // pisar la preferencia guardada para pantallas anchas.
    const narrow = useSyncExternalStore(subscribeNarrow, isNarrow, isNarrowServer);
    const collapsed = preferredCollapsed || narrow;
    // Acordeón por hubs: solo un hub despliega sus hijos (el de la ruta
    // actual al navegar); el resto se lee como siete destinos, no como
    // 30+ filas planas. El chevron abre/cierra sin navegar; el enlace
    // del hub navega a su página.
    // La elección manual vale para la ruta actual; al navegar manda de
    // nuevo el hub de la ruta (sin efecto: se deriva en el render).
    const [hubOverride, setHubOverride] = useState<{ path: string; hub: string | null } | null>(null);
    const openHub = hubOverride?.path === pathname + '?' + search.toString() ? hubOverride.hub : navHubForPathname(pathname, search);
    const toggleHub = (href: string) =>
        setHubOverride({ path: pathname + '?' + search.toString(), hub: openHub === href ? null : href });

    const toggle = useCallback(() => {
        // A ≤900px está plegado sí o sí: el atajo/botón no debe cambiar la
        // preferencia guardada para pantallas anchas.
        if (narrow) return;
        const next = !preferredCollapsed;
        setPreferredCollapsed(next);
        document.cookie = `${SIDEBAR_COLLAPSED_COOKIE}=${next ? '1' : '0'};path=/;max-age=31536000;samesite=lax`;
    }, [narrow, preferredCollapsed]);

    // Ctrl+B / Cmd+B pliega y despliega el lateral (patrón de
    // satnaing/shadcn-admin). Escribiendo en un campo no dispara: ahí
    // Ctrl+B es negrita en editores y el atajo no debe robar la tecla.
    useEffect(() => {
        const onKeyDown = (event: KeyboardEvent) => {
            if (!isSidebarToggleShortcut(event)) return;
            const target = event.target;
            if (
                target instanceof HTMLElement &&
                (target.isContentEditable ||
                    target.tagName === 'INPUT' ||
                    target.tagName === 'TEXTAREA' ||
                    target.tagName === 'SELECT')
            ) {
                return;
            }
            event.preventDefault();
            toggle();
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [toggle]);

    return (
        <aside
            data-collapsed={collapsed || undefined}
            className="sticky top-[var(--shell-top)] z-10 hidden h-[calc(100dvh-var(--shell-top))] shrink-0 flex-col border-r border-theme-separator/50 bg-surface-0/95 pl-[env(safe-area-inset-left)] transition-[width] duration-200 md:flex data-[collapsed]:w-[var(--sidebar-w-collapsed)] w-[var(--sidebar-w)]"
        >
            <div className={narrow ? 'hidden' : 'flex items-center px-2 pt-2 pb-1'}>
                <button
                    onClick={toggle}
                    title={`${collapsed ? t('shell.menu.expand') : t('shell.menu.collapse')} (Ctrl+B)`}
                    aria-label={collapsed ? t('shell.menu.expand') : t('shell.menu.collapse')}
                    aria-expanded={!collapsed}
                    aria-keyshortcuts="Control+B"
                    className={`flex min-h-12 min-w-12 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-surface-2 hover:text-accent-ink ${collapsed ? 'mx-auto' : 'ml-auto'}`}
                >
                    {collapsed ? <ChevronsRight aria-hidden="true" className="h-5 w-5" /> : <ChevronsLeft aria-hidden="true" className="h-5 w-5" />}
                </button>
            </div>

            <nav
                className="scrollbar-hide-default min-h-0 flex-1 overflow-y-auto px-2 pb-4"
                aria-label={t('shell.nav.primaryAria')}
            >
                <ul className="flex flex-col">
                    {NAV_SECTIONS.map((section) => {
                        const showTitle = showsNavSectionTitle(section);
                        return (
                            <li key={section.titleKey ?? section.items[0]?.href}>
                                {showTitle && (
                                    collapsed ? (
                                        <div className="mx-2 my-3 border-t border-theme-separator/50" aria-hidden="true" />
                                    ) : (
                                        <p className="px-3 pb-1 pt-4 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                                            {section.titleKey ? t(section.titleKey) : null}
                                        </p>
                                    )
                                )}
                                <ul className="flex flex-col gap-1">
                                    {section.items.map((item) => (
                                        <li key={item.href}>
                                            <NavLink
                                                item={item}
                                                pathname={pathname}
                                                search={search}
                                                collapsed={collapsed}
                                                open={!collapsed && openHub === item.href}
                                                onToggle={() => toggleHub(item.href)}
                                            />
                                        </li>
                                    ))}
                                </ul>
                            </li>
                        );
                    })}
                </ul>
            </nav>

            {/* Ayuda en la esquina inferior izquierda, separada de la
                lista principal. El pie ocupa su propio espacio (shrink-0)
                y la navegación desplaza por encima: no tapa destinos. */}
            <div data-sidebar-footer className="mt-auto shrink-0 border-t border-theme-separator/50 px-2 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom))]">
                <IntentLink
                    href="/help"
                    aria-label={t('nav.items.ayudaStart')}
                    title={collapsed ? t('nav.items.ayudaStart') : undefined}
                    aria-current={pathname === '/help' ? 'page' : undefined}
                    className={linkClasses(pathname === '/help', collapsed, 'text-base font-medium')}
                >
                    <CircleHelp aria-hidden="true" className={`h-6 w-6 shrink-0 ${pathname === '/help' ? 'text-nav-active' : ''}`} />
                    {!collapsed && <span>{t('nav.items.ayudaStart')}</span>}
                </IntentLink>
            </div>
        </aside>
    );
}

function ariaCurrent(active: boolean, exact: boolean): 'page' | 'true' | undefined {
    if (!active) return undefined;
    return exact ? 'page' : 'true';
}

function NavLink({ item, pathname, search, collapsed, open, onToggle }: {
    item: NavItem;
    pathname: string;
    search: URLSearchParams;
    collapsed: boolean;
    open: boolean;
    onToggle: () => void;
}) {
    const t = useT();
    const mode = useExperienceMode();
    const label = t(plainLabelKey(item.labelKey, mode));
    const active = isNavItemActive(pathname, item.href, search);
    // Un padre se ilumina cuando la ruta cae en un hijo suyo, para que la
    // rama "Research" siga visible dentro de /research/news.
    const branchActive = active || (item.children ?? []).some((child) => isNavItemActive(pathname, child.href, search));
    const childrenId = `sidebar-hub-${item.href.replace(/[^a-z0-9]+/gi, '-')}`;

    return (
        <>
            <div className="flex items-center gap-2">
                <IntentLink
                    href={item.href}
                    aria-label={label}
                    title={collapsed ? label : undefined}
                    aria-current={ariaCurrent(active, isNavItemExact(pathname, item.href, search))}
                    className={`${linkClasses(active, collapsed, 'text-sm', branchActive)} min-w-0 flex-1`}
                >
                    {item.icon && <item.icon aria-hidden="true" className={`h-5 w-5 shrink-0 ${active ? 'text-nav-active' : ''}`} />}
                    {!collapsed && <span className="truncate">{label}</span>}
                </IntentLink>
                {!collapsed && item.children && (
                    <button
                        type="button"
                        onClick={onToggle}
                        aria-expanded={open}
                        aria-controls={childrenId}
                        aria-label={t(open ? 'shell.nav.collapseHub' : 'shell.nav.expandHub', { name: label })}
                        className="flex min-h-12 min-w-12 shrink-0 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-surface-2 hover:text-accent-ink"
                    >
                        <ChevronDown aria-hidden="true" className={`h-5 w-5 transition-transform ${open ? 'rotate-180' : ''}`} />
                    </button>
                )}
            </div>
            {open && item.children && (
                <ul id={childrenId} className="mt-1 flex flex-col gap-1 border-l border-theme-separator/50 pl-3">
                    {item.children.map((child) => {
                        const childActive = isNavItemActive(pathname, child.href, search);
                        return (
                            <li key={child.href}>
                                <IntentLink
                                    href={child.href}
                                    aria-label={t(plainLabelKey(child.labelKey, mode))}
                                    aria-current={ariaCurrent(childActive, isNavItemExact(pathname, child.href, search))}
                                    className={linkClasses(childActive, collapsed, 'text-sm')}
                                >
                                    <span className="truncate">{t(plainLabelKey(child.labelKey, mode))}</span>
                                </IntentLink>
                            </li>
                        );
                    })}
                </ul>
            )}
        </>
    );
}

/**
 * La barra teal del item activo se dibuja con un pseudo-elemento en vez de con
 * `border-l-2`: un borde real cambia el ancho de la caja al alternar estados
 * y hace que el redondeo se corte en la esquina.
 */
function linkClasses(active: boolean, collapsed: boolean, extra = 'text-sm', branch = false) {
    return [
        'relative flex min-h-12 items-center gap-3 rounded-lg px-3 py-2 transition-colors',
        extra,
        collapsed ? 'justify-center' : '',
        active
            ? 'bg-surface-2/90 font-medium text-ink-maximum ring-1 ring-inset ring-theme-separator/60 before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full before:bg-nav-active'
            : branch
              // La rama contiene la pagina actual, pero el padre NO es la
              // pagina: texto claro sin fondo ni barra, para que no parezca
              // un segundo destino activo (F283).
              ? 'text-ink-heading hover:bg-surface-2 hover:text-accent-ink'
              : 'text-foreground hover:bg-surface-2/60 hover:text-accent-ink',
    ].join(' ');
}
