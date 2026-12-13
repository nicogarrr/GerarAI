'use client';

import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { Info } from 'lucide-react';
import { useT } from '@/lib/i18n/client';

/**
 * Viñeta (i) junto al título (orden de Nicolás, 2026-12-13): las
 * explicaciones, la metodología y la procedencia salen de la vista
 * principal y solo aparecen al clicar, tocar, pasar el ratón o llegar
 * por teclado. Nunca hover-only: el disparador es un <button> real de
 * 44 px con aria-expanded/aria-controls, Escape cierra y un clic fuera
 * también. El contenido no se pinta hasta abrirse.
 */
export function InfoTip({
    children,
    label,
    align = 'start',
    className = '',
}: {
    children: ReactNode;
    /** Contexto para lector de pantalla («Más información: Valoración»). */
    label?: string;
    align?: 'start' | 'end';
    className?: string;
}) {
    const t = useT();
    const [open, setOpen] = useState(false);
    const [pinned, setPinned] = useState(false);
    const panelId = useId();
    const rootRef = useRef<HTMLSpanElement>(null);

    useEffect(() => {
        if (!open) return;
        const onPointerDown = (event: PointerEvent) => {
            if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
                setOpen(false);
                setPinned(false);
            }
        };
        document.addEventListener('pointerdown', onPointerDown);
        return () => document.removeEventListener('pointerdown', onPointerDown);
    }, [open ]);

    const ariaLabel = label ? `${t('ui.infoTip')}: ${label}` : t('ui.infoTip');
    return (
        <span
            ref={rootRef}
            className={`relative inline-flex shrink-0 align-middle ${className}`}
            onMouseEnter={() => setOpen(true)}
            onMouseLeave={() => { if (!pinned) setOpen(false); }}
        >
            <button
                type="button"
                aria-label={ariaLabel}
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => {
                    const next = !(open && pinned);
                    setPinned(next);
                    setOpen(next);
                }}
                onKeyDown={(event) => {
                    if (event.key === 'Escape') {
                        setOpen(false);
                        setPinned(false);
                    }
                }}
                className="-my-2 flex size-11 cursor-pointer items-center justify-center rounded-full text-gray-500 transition-colors hover:text-teal-300 focus-visible:text-teal-300"
            >
                <Info aria-hidden="true" className="h-4 w-4" />
            </button>
            {open ? (
                <span
                    id={panelId}
                    className={`absolute top-full z-50 mt-1 block w-80 max-w-[calc(100vw-2rem)] space-y-2 rounded-xl border border-gray-700 bg-gray-900 p-3.5 text-left text-sm font-normal leading-6 text-gray-300 shadow-xl ${align === 'end' ? 'right-0' : 'left-0'}`}
                >
                    {children}
                </span>
            ) : null}
        </span>
    );
}
