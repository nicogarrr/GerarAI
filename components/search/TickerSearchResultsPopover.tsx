'use client';

// Desplegable de sugerencias del buscador de ticker. La maquinaria Popover
// (floating-ui, colisiones, portal, capa de cierre) viaja en un chunk
// diferido: solo hace falta cuando hay sugerencias que pintar, y /research,
// Form 4 o Alertas cargaban ~27KB min de radix en el arranque por un
// desplegable que casi siempre permanece cerrado. El ancla es el div del
// input, ya montado eager, referenciado con virtualRef (sin remontar el
// input ni perder el foco al cargar el chunk).

import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover';
import { TrendingUp } from 'lucide-react';
import { formatCompanyName } from '@/lib/format';
import { listMaxHeightStyle } from './list-fit';
import { useLocale, useT } from '@/lib/i18n/client';
import type { RefObject } from 'react';

type Props = {
    anchorRef: RefObject<HTMLDivElement | null>;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    dropdownSide?: 'bottom';
    listMaxHeight: number | null;
    listId: string;
    results: StockWithWatchlistStatus[];
    active: number;
    disabled: boolean;
    disabledSymbols: string[];
    onChoose: (stock: StockWithWatchlistStatus) => void;
};

// La opción puede aún no existir al pulsar una flecha que abre el
// portal. Desplazarla al montar mantiene visible la selección por teclado.
function revealActiveOption(option: HTMLButtonElement | null) {
    option?.scrollIntoView({ block: 'nearest' });
}

export default function TickerSearchResultsPopover({ anchorRef, open, onOpenChange, dropdownSide, listMaxHeight, listId, results, active, disabled, disabledSymbols, onChoose }: Props) {
    const ti = useT();
    const locale = useLocale();

    return (
        <Popover open={open} onOpenChange={onOpenChange}>
            <PopoverAnchor virtualRef={anchorRef} />
            <PopoverContent align="start" side={dropdownSide} avoidCollisions={dropdownSide === undefined} onOpenAutoFocus={(event) => event.preventDefault()} onCloseAutoFocus={(event) => event.preventDefault()} onInteractOutside={(event) => { if (event.target instanceof Node && anchorRef.current?.contains(event.target)) event.preventDefault(); }} className="z-[80] w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-2rem)] border-gray-700 bg-gray-800 p-0 shadow-lg">
                {/* Con dirección forzada no hay var de espacio disponible de
                    Radix (sin colisiones): tope de clase 15rem/40dvh y, si se
                    pudo medir, la altura real bajo el input (visual viewport
                    con teclado). La lista lleva su propio scroll. */}
                <div id={listId} role="listbox" aria-label={ti('search.companies')} style={dropdownSide ? listMaxHeightStyle(listMaxHeight) : undefined} className={`${dropdownSide ? 'max-h-[min(15rem,40dvh)]' : 'max-h-[min(15rem,var(--radix-popover-content-available-height))]'} w-full overscroll-contain overflow-auto rounded-md`}>
                    {results.map((stock, index) => (
                        <button
                            key={`${stock.symbol}-${index}`}
                            type="button"
                            ref={open && active === index ? revealActiveOption : undefined}
                            id={`${listId}-${index}`}
                            role="option"
                            tabIndex={-1}
                            disabled={disabled || disabledSymbols.includes(stock.symbol.toUpperCase())}
                            aria-disabled={disabled || disabledSymbols.includes(stock.symbol.toUpperCase())}
                            aria-selected={active === index}
                            onPointerDown={(event) => event.preventDefault()}
                            onClick={() => onChoose(stock)}
                            className={`flex ${active === index ? 'bg-gray-700' : ''} min-h-11 w-full items-center gap-3 border-b border-gray-700 px-4 py-3 text-left last:border-0 hover:bg-gray-700`}
                        >
                            <TrendingUp aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-400" />
                            <span className="min-w-0">
                                <span className="block font-medium text-white">{stock.symbol}{disabledSymbols.includes(stock.symbol.toUpperCase()) ? ` · ${ti('search.following')}` : ''}</span>
                                <span className="block break-words text-sm text-gray-400 line-clamp-2">{formatCompanyName(stock.name, locale)}{stock.exchange ? ` · ${stock.exchange}` : ''}{stock.isin ? ` · ${stock.isin}` : ''}</span>
                            </span>
                        </button>
                    ))}
                </div>
            </PopoverContent>
        </Popover>
    );
}
