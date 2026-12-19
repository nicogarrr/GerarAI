'use client';

import Link from 'next/link';

import { useExperienceMode } from '@/components/ui/experience-mode';
import { moverDisplayName } from '@/lib/market/mover-display';

/**
 * Nombre de un mover de Mercado en Explorar. Hoja de presentación: recibe
 * solo strings serializables y lee el nivel del provider que ya monta el
 * layout (sin lecturas nuevas en el servidor). En Simple la empresa es lo
 * reconocible y encabeza la fila («NVIDIA» grande, NVDA debajo); en
 * Intermedio y Experto la fila es la de siempre. El nombre roto del master
 * («CSL default.aspx.») no se publica en ningún nivel, igual que en la
 * tarjeta de Watchlist de Inicio. Mismo destino y misma cifra en todos.
 */
export function MoverName({ name, ticker }: { name: string | null; ticker: string }) {
    const simple = useExperienceMode() === 'principiante';
    const displayName = moverDisplayName(name, ticker);
    const featured = simple ? displayName : null;
    return (
        <div className="min-w-0 flex-1">
            <Link className="relative wrap-anywhere text-base font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']" href={`/research/${encodeURIComponent(ticker)}`}>
                {featured ?? ticker}
            </Link>
            {featured ? (
                <p className="wrap-anywhere text-sm text-gray-400">{ticker}</p>
            ) : displayName ? (
                <p className="wrap-anywhere text-sm text-gray-400" title={displayName}>{displayName}</p>
            ) : null}
        </div>
    );
}
