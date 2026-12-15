'use client';

import type { ReactNode } from 'react';
import { usePathname } from 'next/navigation';
import BottomNav from '@/components/layout/BottomNav';

export default function PublicShell({ children, className, signedIn }: { children: ReactNode; className: string; signedIn: boolean }) {
    const pathname = usePathname();
    // Único dueño de la barra y su espacio, también al cambiar de ruta sin remontar el layout.
    const showBottomNav = signedIn && (pathname === '/estado' || pathname === '/help' || pathname?.startsWith('/help/'));
    return (
        <div className={showBottomNav ? `${className} pb-[calc(4.5rem+env(safe-area-inset-bottom))] md:pb-0` : className}>
            {children}
            {showBottomNav ? <BottomNav /> : null}
        </div>
    );
}
