'use client';

import { useRef, useState } from 'react';
import { ChevronDown, List } from 'lucide-react';

export interface MetodologiaTocItem {
    href: string;
    label: string;
}

/**
 * Índice de /metodologia.
 *
 * Móvil (<sm): antes era la misma fila de pastillas desplazable que en
 * escritorio, pero a 320px solo se veía la primera de las 10 secciones
 * (294px visibles de 2074px de contenido, medido en la QA del 2026-12-15)
 * y nada indicaba que la fila se podía desplazar. Ahora es un selector
 * plegable «Ir a una sección» con las 10 anclas completas. La lista se
 * renderiza siempre en el HTML (solo se oculta visualmente): las anclas
 * existen sin JS y los enlaces #sección no cambian.
 *
 * sm+: se conserva la fila horizontal de pastillas tal cual.
 */
export default function MetodologiaToc({
    items,
    mobileLabel,
    ariaLabel,
}: {
    items: MetodologiaTocItem[];
    mobileLabel: string;
    ariaLabel: string;
}) {
    const [open, setOpen] = useState(false);
    const trigger = useRef<HTMLButtonElement>(null);
    return (
        <nav aria-label={ariaLabel} className="sticky top-[calc(var(--safe-top)+4.75rem)] z-40 sm:top-[calc(var(--safe-top)+5rem)]">
            <div
                className="rounded-2xl border border-surface-2/80 appearance-light:border-border/80 bg-surface-0/90 backdrop-blur sm:hidden"
                onKeyDown={(event) => {
                    if (event.key === 'Escape' && open) {
                        event.stopPropagation();
                        setOpen(false);
                        trigger.current?.focus();
                    }
                }}
            >
                <button
                    type="button"
                    ref={trigger}
                    aria-expanded={open}
                    aria-controls="metodologia-toc-secciones"
                    onClick={() => setOpen((value) => !value)}
                    className="flex min-h-11 w-full items-center justify-between gap-2 px-4 text-sm font-medium text-ink-emphasis"
                >
                    <span className="inline-flex items-center gap-2">
                        <List className="h-4 w-4" aria-hidden="true" />
                        {mobileLabel}
                    </span>
                    <ChevronDown className={`h-4 w-4 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                </button>
                <ul
                    id="metodologia-toc-secciones"
                    hidden={!open}
                    className="max-h-[55dvh] overflow-y-auto overscroll-contain border-t border-surface-2/80 appearance-light:border-border/80 p-1.5"
                >
                    {items.map((item) => (
                        <li key={item.href}>
                            <a
                                href={item.href}
                                onClick={() => setOpen(false)}
                                className="flex min-h-11 items-center rounded-lg px-3 text-sm font-medium text-ink-emphasis transition-colors hover:bg-theme-separator/40 hover:text-accent-ink"
                            >
                                {item.label}
                            </a>
                        </li>
                    ))}
                </ul>
            </div>
            <div className="-mx-1 hidden gap-2 overflow-x-auto rounded-full border border-surface-2/80 appearance-light:border-border/80 bg-surface-0/90 p-1.5 backdrop-blur sm:flex">
                {items.map((item) => (
                    <a key={item.href} href={item.href} className="inline-flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-full border border-theme-separator px-4 text-sm font-medium text-ink-emphasis transition-colors hover:border-teal-500 hover:text-accent-ink">
                        {item.label}
                    </a>
                ))}
            </div>
        </nav>
    );
}
