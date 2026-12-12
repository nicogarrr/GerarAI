'use client';

import { useId, useState, type ReactNode } from 'react';
import { CircleHelp } from 'lucide-react';

/**
 * Explicacion a un toque, nunca solo al pasar el raton (A24-2, P1 hover-only).
 *
 * El patron anterior era el atributo title en un <span>: invisible en movil
 * (no hay hover), inalcanzable por teclado y mudo para lector de pantalla.
 * Aqui la etiqueta visible ES el boton (min-h-11, foco visible global,
 * aria-expanded/aria-controls) y la explicacion se despliega en linea,
 * en el flujo, con tinta gray-500 real (#a1a1aa, 7,4:1 sobre surface-1).
 * Sin claves i18n nuevas: la explicacion llega ya traducida por props.
 */
export function Explained({
    explanation,
    children,
    className = '',
}: {
    explanation: string;
    children: ReactNode;
    className?: string;
}) {
    const [open, setOpen] = useState(false);
    const panelId = useId();
    return (
        <span className="inline-flex max-w-full flex-col items-start">
            <button
                type="button"
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => setOpen((v) => !v)}
                className={`inline-flex min-h-11 cursor-pointer items-center gap-1 text-left underline decoration-dotted decoration-gray-500 underline-offset-4 hover:text-gray-200 ${className}`}
            >
                {children}
                <CircleHelp aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-gray-500" />
            </button>
            {open ? (
                <span id={panelId} className="block max-w-prose pb-1 text-xs leading-5 text-gray-500">
                    {explanation}
                </span>
            ) : null}
        </span>
    );
}
