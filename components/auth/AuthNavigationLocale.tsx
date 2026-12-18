'use client';

import { createContext, useContext, type ReactNode } from 'react';
import { useLocale } from '@/lib/i18n/client';
import { localizedPublicHref } from '@/lib/public/navigation-locale';

const ExplicitSpanish = createContext(false);

/** Propaga la elección de esta URL sin leer ni escribir preferencias. */
export function AuthNavigationLocale({ explicitSpanish, children }: { explicitSpanish: boolean; children: ReactNode }) {
    return <ExplicitSpanish.Provider value={explicitSpanish}>{children}</ExplicitSpanish.Provider>;
}

export function useAuthPublicHref() {
    const locale = useLocale();
    const explicitSpanish = useContext(ExplicitSpanish);
    return (href: string) => localizedPublicHref(href, locale, explicitSpanish);
}
