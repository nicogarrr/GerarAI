'use client';

import dynamic from 'next/dynamic';
import { usePathname } from 'next/navigation';
import { Suspense, useEffect, useState } from 'react';

/**
 * Puerta del tour guiado: `GuidedTour` solo se muestra con `?tour=1`
 * (se pide desde Ayuda), pero el layout lo importaba en estatico y su
 * codigo viajaba e hidrataba en TODAS las paginas autenticadas.
 *
 * La puerta lee la query de `window.location` al navegar (sin
 * useSearchParams: eso obligaria a un Suspense en cada pagina y
 * arrastraria el shell a CSR) y solo entonces importa el tour. Una vez
 * activado queda montado: el tour navega entre pestanas y el parametro
 * desaparece de la URL en el primer paso, pero el recorrido sigue.
 */
const GuidedTour = dynamic(() => import('@/components/GuidedTour'), { ssr: false });

export default function GuidedTourGate({ userId }: { userId: string }) {
    const pathname = usePathname();
    const [active, setActive] = useState(false);

    useEffect(() => {
        if (active) return;
        if (new URLSearchParams(window.location.search).get('tour') === '1') {
            setActive(true);
        }
    }, [active, pathname]);

    if (!active) return null;
    // GuidedTour usa useSearchParams: necesita su propio Suspense, igual
    // que cuando el layout lo montaba directamente.
    return (
        <Suspense fallback={null}>
            <GuidedTour userId={userId} />
        </Suspense>
    );
}
