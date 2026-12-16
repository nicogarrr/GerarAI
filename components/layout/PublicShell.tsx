'use client';

import type { ReactNode } from 'react';
import { usePathname } from 'next/navigation';
import BottomNav from '@/components/layout/BottomNav';

export default function PublicShell({ children, className, signedIn }: { children: ReactNode; className: string; signedIn: boolean }) {
    const pathname = usePathname();
    // Único dueño de la barra y su espacio, también al cambiar de ruta sin remontar el layout.
    // El hueco es el token --bottom-nav-clearance (no un 4.5rem fijo): con
    // letra grande la barra mide 5.6rem y el fijo tapaba el final de Ayuda.
    const showBottomNav = signedIn && (pathname === '/estado' || pathname === '/help' || pathname?.startsWith('/help/'));
    return (
        <div className={showBottomNav ? `${className} pb-[var(--bottom-nav-clearance)] md:pb-0` : className}>
            {children}
            {showBottomNav ? <BottomNav /> : null}
        </div>
    );
}
