'use client'

import IntentLink from '@/components/layout/IntentLink'
import {usePathname, useSearchParams} from 'next/navigation'
import {isNavItemActive, isNavItemExact, navHubForPathname, NAV_SECTIONS, showsNavSectionTitle, type NavItem} from '@/lib/constants'
import {useT} from '@/lib/i18n/client'
import {useExperienceMode} from '@/components/ui/experience-mode'
import {plainLabelKey} from '@/lib/ui/experience-mode'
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
        <ul className="flex min-h-full max-w-full flex-col gap-1 p-2 text-sm font-medium">
            {/* Ayuda lo primero y con nombre completo: al pie, tras el scroll
                de la lista, no la encontraba quien más la necesita. */}
            <li className="shrink-0 pb-2">
                <IntentLink
                    href="/help"
                    aria-current={pathname === '/help' ? 'page' : undefined}
                    className={`${classes(pathname === '/help', 'text-base', false, simple)} border border-teal-500/40 bg-nav-active/10 font-semibold text-overlay-help-ink`}
                >
                    <CircleHelp aria-hidden="true" className="h-6 w-6 shrink-0" />
                    <span>{t('nav.items.ayudaStart')}</span>
                </IntentLink>
            </li>
            {NAV_SECTIONS.map((section) => (
                <li key={section.titleKey ?? section.items[0]?.href}>
                    {showsNavSectionTitle(section) && (
                        <p className="px-1 pb-1 pt-4 text-xs font-semibold uppercase tracking-wide text-foreground">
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
    const mode = useExperienceMode()
    const simple = mode === 'principiante'
    const label = t(plainLabelKey(item.labelKey, mode))
    const active = isNavItemActive(pathname, item.href, search)
    const branchActive = active || (item.children ?? []).some((child) => isNavItemActive(pathname, child.href, search))
    const childrenId = `drawer-hub-${item.href.replace(/[^a-z0-9]+/gi, '-')}`

    return (
        <>
            <div className="flex items-center gap-2">
                <IntentLink
                    href={item.href}
                    aria-current={ariaCurrent(active, isNavItemExact(pathname, item.href, search))}
                    className={`${classes(active, 'text-base', branchActive, simple)} min-w-0 flex-1`}
                >
                    {item.icon && <item.icon aria-hidden="true" className="h-5 w-5 shrink-0" />}
                    <span className="truncate">{label}</span>
                </IntentLink>
                {item.children && (
                    <button
                        type="button"
                        onClick={onToggle}
                        aria-expanded={open}
                        aria-controls={childrenId}
                        aria-label={t(open ? 'shell.nav.collapseHub' : 'shell.nav.expandHub', {name: label})}
                        className="flex min-h-12 min-w-12 shrink-0 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-surface-2/70 hover:text-accent-ink"
                    >
                        <ChevronDown aria-hidden="true" className={`h-5 w-5 transition-transform ${open ? 'rotate-180' : ''}`} />
                    </button>
                )}
            </div>
            {open && item.children && (
                <ul id={childrenId} className="mt-1 flex flex-col gap-1 border-l border-theme-separator/50 pl-3">
                    {item.children.map((child) => {
                        const childActive = isNavItemActive(pathname, child.href, search)
                        return (
                            <li className="shrink-0" key={child.href}>
                                <IntentLink
                                    href={child.href}
                                    aria-current={ariaCurrent(childActive, isNavItemExact(pathname, child.href, search))}
                                    className={classes(childActive, 'text-base', false, simple)}
                                >
                                    <span className="truncate">{t(plainLabelKey(child.labelKey, mode))}</span>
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
        // Suelo táctil 48 px en todos los niveles; Simple conserva algo
        // más de aire vertical (py-2.5) para acertar con el dedo.
        `relative flex min-h-12 items-center gap-3 rounded-lg px-3 ${simple ? 'py-2.5' : 'py-2'} transition-colors`,
        size,
        active
            ? 'bg-surface-2/70 text-ink-heading before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-nav-active'
            : branch
              // Rama con la pagina actual debajo: texto claro sin fondo ni
              // barra; el padre no es un segundo destino activo (F283).
              ? 'text-ink-heading hover:bg-surface-2/70 hover:text-accent-ink'
              : 'text-foreground hover:bg-surface-2/70 hover:text-accent-ink',
    ].join(' ')
}

export default NavItems
