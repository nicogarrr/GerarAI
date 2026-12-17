'use client';

import { useRef, useState, type ReactNode } from 'react';
import { Info } from 'lucide-react';
import { useT } from '@/lib/i18n/client';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';

/**
 * Viñeta (i) junto al título. La ayuda se puede abrir al pasar el ratón
 * o fijar con clic, toque o teclado. El popover de la app evita recortes
 * junto al borde de la pantalla y dentro de paneles con overflow.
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
    const [mode, setMode] = useState<'closed' | 'hover' | 'pinned'>('closed');
    const panel = useRef<HTMLDivElement>(null);
    const ariaLabel = label ? `${t('ui.infoTip')}: ${label}` : t('ui.infoTip');

    return (
        <Popover open={mode !== 'closed'} onOpenChange={(open) => setMode(open ? 'pinned' : 'closed')}>
            <span
                className={`relative inline-flex shrink-0 align-middle ${className}`}
                onMouseEnter={() => setMode((current) => current === 'closed' ? 'hover' : current)}
                onMouseLeave={() => setMode((current) => current === 'hover' ? 'closed' : current)}
            >
                <PopoverTrigger
                    type="button"
                    aria-label={ariaLabel}
                    onKeyDown={(event) => {
                        // La explicación larga se puede recorrer con el teclado sin
                        // sacar el foco del botón ni desplazar el resto de la página.
                        const box = panel.current;
                        if (mode !== 'pinned' || !box || box.scrollHeight <= box.clientHeight) return;
                        if (event.key === 'PageDown') box.scrollTop += box.clientHeight - 24;
                        else if (event.key === 'PageUp') box.scrollTop -= box.clientHeight - 24;
                        else if (event.key === 'Home') box.scrollTop = 0;
                        else if (event.key === 'End') box.scrollTop = box.scrollHeight;
                        else return;
                        event.preventDefault();
                    }}
                    onClick={(event) => {
                        // El primer clic tras el hover fija la ayuda en vez de cerrarla.
                        if (mode === 'hover') {
                            event.preventDefault();
                            setMode('pinned');
                        }
                    }}
                    className="-my-2 flex size-11 cursor-pointer items-center justify-center rounded-full text-muted-foreground transition-colors hover:text-accent-ink focus-visible:text-accent-ink"
                >
                    <Info aria-hidden="true" className="h-4 w-4" />
                </PopoverTrigger>
                <PopoverContent
                    align={align}
                    aria-label={ariaLabel}
                    sideOffset={0}
                    collisionPadding={12}
                    ref={panel}
                    onOpenAutoFocus={(event) => event.preventDefault()}
                    onCloseAutoFocus={(event) => event.preventDefault()}
                    className="max-h-[min(60dvh,var(--radix-popover-content-available-height))] w-80 max-w-[calc(100vw-2rem)] space-y-2 overflow-y-auto rounded-xl border-theme-separator bg-surface-0 p-3.5 text-left text-base font-normal leading-6 text-chrome-ink shadow-xl"
                >
                    {children}
                </PopoverContent>
            </span>
        </Popover>
    );
}
