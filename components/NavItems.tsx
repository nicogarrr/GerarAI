'use client'

import IntentLink from '@/components/layout/IntentLink'
import {usePathname, useSearchParams} from 'next/navigation'
import {isNavItemActive, isNavItemExact, navHubForPathname, NAV_SECTIONS, showsNavSectionTitle, type NavItem} from '@/lib/constants'
import {useT} from '@/lib/i18n/client'
import {useExperienceMode} from '@/components/ui/experience-mode'
import {ChevronDown, CircleHelp} from 'lucide-react'
import {useState} from 'react'

/**
 * Version movil del menu. Comparte arbol, reglas de estado activo y titulos con
 * `components/layout/Sidebar.tsx`; lo unico que cambia son las alturas tactiles
 * (min-h-11) y que aqui no hay version plegable.
 */
const NavItems = () => {
    const pathname = usePathname()
    const search = useSearchParams()
    const t = useT()
    // Simple: filas de 48 px e iconos de 20 px (antes 44/16 en los tres
    // niveles: el nivel no se notaba en la navegacion).
    const simple = useExperienceMode() === 'principiante'
    // Mismo acordeón que el Sidebar: un solo hub abierto (el de la ruta),
    // siete destinos a la vista en vez de 30+ filas planas en el cajón.
    const [hubOverride, setHubOverride] = useState<{path: string; hub: string | null} | null>(null)
    const openHub = hubOverride?.path === pathname + '?' + search.toString() ? hubOverride.hub : navHubForPathname(pathname, search)
    const toggleHub = (href: string) =>
        setHubOverride({path: pathname + '?' + search.toString(), hub: openHub === href ? null : href})

    return (
        <ul className="flex min-h-full max-w-full flex-col p-2 text-sm font-medium">
            {NAV_SECTIONS.map((section) => (
                <li key={section.titleKey ?? section.items[0]?.href}>
                    {showsNavSectionTitle(section) && (
                        <p className="px-1 pb-1 pt-4 text-xs font-semibold uppercase tracking-wide text-gray-400">
                            {section.titleKey ? t(section.titleKey) : null}
                        </p>
                    )}
                    <ul className="flex flex-col gap-1">
                        {section.items.map((item) => (
                            <li className="shrink-0" key={item.href}>
                                <ItemLink
                                    item={item}
                                    pathname={pathname}
                                    search={search}
                                    open={openHub === item.href}
                                    onToggle={() => toggleHub(item.href)}
                                />
                            </li>
                        ))}
                    </ul>
                </li>
            ))}
            {/* Ayuda en la esquina inferior izquierda del cajón, separada
                de la lista principal: mt-auto la empuja al pie cuando sobra
                alto y queda tras el scroll cuando la lista crece. */}
            <li className="mt-auto shrink-0 border-t border-gray-700/50 pt-2">
                <IntentLink
                    href="/help"
                    aria-current={pathname === '/help' ? 'page' : undefined}
                    className={classes(pathname === '/help', 'text-base', false, simple)}
                >
                    <CircleHelp aria-hidden="true" className={`${simple ? 'h-5 w-5' : 'h-4 w-4'} shrink-0`} />
                    <span className="truncate">{t('nav.items.ayuda')}</span>
                </IntentLink>
            </li>
        </ul>
    )
}

function ariaCurrent(active: boolean, exact: boolean): 'page' | 'true' | undefined {
    if (!active) return undefined
    return exact ? 'page' : 'true'
}

function ItemLink({item, pathname, search, open, onToggle}: {
    item: NavItem
    pathname: string
    search: URLSearchParams
    open: boolean
    onToggle: () => void
}) {
    const t = useT()
    const simple = useExperienceMode() === 'principiante'
    const active = isNavItemActive(pathname, item.href, search)
    const branchActive = active || (item.children ?? []).some((child) => isNavItemActive(pathname, child.href, search))
    const childrenId = `drawer-hub-${item.href.replace(/[^a-z0-9]+/gi, '-')}`

    return (
        <>
            <div className="flex items-center gap-1">
                <IntentLink
                    href={item.href}
                    aria-current={ariaCurrent(active, isNavItemExact(pathname, item.href, search))}
                    className={`${classes(active, 'text-base', branchActive, simple)} min-w-0 flex-1`}
                >
                    {item.icon && <item.icon aria-hidden="true" className={`${simple ? 'h-5 w-5' : 'h-4 w-4'} shrink-0`} />}
                    <span className="truncate">{t(item.labelKey)}</span>
                </IntentLink>
                {item.children && (
                    <button
                        type="button"
                        onClick={onToggle}
                        aria-expanded={open}
                        aria-controls={childrenId}
                        aria-label={t(open ? 'shell.nav.collapseHub' : 'shell.nav.expandHub', {name: t(item.labelKey)})}
                        className={`flex ${simple ? 'min-h-12 min-w-12' : 'min-h-11 min-w-11'} shrink-0 items-center justify-center rounded-lg text-gray-500 transition-colors hover:bg-gray-800/70 hover:text-teal-300`}
                    >
                        <ChevronDown aria-hidden="true" className={`${simple ? 'h-5 w-5' : 'h-4 w-4'} transition-transform ${open ? 'rotate-180' : ''}`} />
                    </button>
                )}
            </div>
            {open && item.children && (
                <ul id={childrenId} className="mt-1 flex flex-col gap-1 border-l border-gray-700/50 pl-3">
                    {item.children.map((child) => {
                        const childActive = isNavItemActive(pathname, child.href, search)
                        return (
                            <li className="shrink-0" key={child.href}>
                                <IntentLink
                                    href={child.href}
                                    aria-current={ariaCurrent(childActive, isNavItemExact(pathname, child.href, search))}
                                    className={classes(childActive, 'text-base', false, simple)}
                                >
                                    <span className="truncate">{t(child.labelKey)}</span>
                                </IntentLink>
                            </li>
                        )
                    })}
                </ul>
            )}
        </>
    )
}

/** Mismo tratamiento activo que en desktop: barra teal, no solo un fondo. */
function classes(active: boolean, size = 'text-base', branch = false, simple = false) {
    return [
        simple
            ? 'relative flex min-h-12 items-center gap-3 rounded-lg px-3 py-2.5 transition-colors'
            : 'relative flex min-h-11 items-center gap-2 rounded-lg px-2 py-2 transition-colors',
        size,
        active
            ? 'bg-gray-800/70 text-gray-100 before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-teal-400'
            : branch
              // Rama con la pagina actual debajo: texto claro sin fondo ni
              // barra; el padre no es un segundo destino activo (F283).
              ? 'text-gray-100 hover:bg-gray-800/70 hover:text-teal-300'
              : 'text-gray-400 hover:bg-gray-800/70 hover:text-teal-300',
    ].join(' ')
}

export default NavItems
