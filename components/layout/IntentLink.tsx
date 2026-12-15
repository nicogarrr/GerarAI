'use client';

import Link from 'next/link';
import { useState, type ComponentProps } from 'react';

/**
 * Enlace de navegacion que precarga la pagina COMPLETA solo cuando el usuario
 * muestra intencion (raton encima o foco de teclado), no al montar el menu.
 * En tactil no se precarga al tocar: el touchstart llega un instante antes
 * del clic, asi que la precarga no adelanta nada y compite con la propia
 * navegacion del toque (doble render RSC del destino en el movil, p. ej.
 * la barra inferior, que parecia no navegar).
 *
 * Antes cada carga de pagina disparaba `prefetch` forzado de todos los
 * destinos del menu (Sidebar + NavItems repiten los mismos ~16 destinos):
 * ~32 renders de servidor de 1-2,5 s que competian con los datos de la propia
 * pagina. Con intencion, la navegacion sigue siendo instantanea para el
 * destino al que el usuario se dirige.
 */
export default function IntentLink(props: Omit<ComponentProps<typeof Link>, 'prefetch'>) {
    const [intent, setIntent] = useState(false);
    const { onPointerEnter, onFocus, ...rest } = props;
    return (
        <Link
            {...rest}
            prefetch={intent ? true : false}
            onPointerEnter={(event) => {
                // Un toque también puede emitir mouseenter y foco de
                // compatibilidad. No son intención de precargar.
                if (event.pointerType === 'mouse') setIntent(true);
                onPointerEnter?.(event);
            }}
            onFocus={(event) => {
                if (event.currentTarget.matches(':focus-visible')) setIntent(true);
                onFocus?.(event);
            }}
        />
    );
}
