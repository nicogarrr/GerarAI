'use client';

import { useLinkStatus } from 'next/link';

import { useT } from '@/lib/i18n/client';

/**
 * Indicador discreto de navegación en curso dentro de `<Link>`.
 * Solo se monta en DOM mientras la transición RSC está pendiente (`pending`),
 * sin desplazar el layout ni alterar etiquetas en SSR o tests estáticos.
 * El punto es de 6 px y no se percibe como «algo está pasando» durante una
 * navegación lenta (la ficha puede tardar decenas de segundos en confirmar
 * el cambio de pestaña): el texto solo-lectores anuncia la espera.
 */
export function LinkPendingIndicator() {
    const { pending } = useLinkStatus();
    const ti = useT();
    if (!pending) return null;
    return (
        <>
            <span
                aria-hidden="true"
                className="ml-1.5 inline-block size-1.5 shrink-0 animate-pulse rounded-full bg-current opacity-80"
            />
            <span className="sr-only">{ti('common.states.loading')}</span>
        </>
    );
}
