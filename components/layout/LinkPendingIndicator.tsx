'use client';

import { useLinkStatus } from 'next/link';

/**
 * Indicador discreto de navegación en curso dentro de `<Link>`.
 * Solo se monta en DOM mientras la transición RSC está pendiente (`pending`),
 * sin desplazar el layout ni alterar etiquetas en SSR o tests estáticos.
 */
export function LinkPendingIndicator() {
    const { pending } = useLinkStatus();
    if (!pending) return null;
    return (
        <span
            aria-hidden="true"
            className="ml-1.5 inline-block size-1.5 shrink-0 animate-pulse rounded-full bg-current opacity-80"
        />
    );
}
