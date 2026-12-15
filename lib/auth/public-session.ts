import { cache } from 'react';
import { headers } from 'next/headers';

import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { getAuth } from '@/lib/better-auth/auth';

/**
 * Sesión de una página pública, resuelta UNA vez por petición.
 *
 * La raíz `/` la pedía dos veces en el mismo render: el shell público
 * (`isPublicSignedIn`, para el CTA) y la propia landing (para redirigir a
 * `/inicio` con sesión), y cada una pagaba su validación contra la base
 * de datos — en frío eso se suma al TTFB del documento. `cache` de React
 * memoiza solo dentro de la petición: ni datos de otra visita ni sesión
 * vieja entre peticiones, y la validez la sigue decidiendo better-auth
 * contra la DB en cada petición con cookie.
 *
 * Sin cookie de sesión no se paga la validación (`readSessionWhenCookies`)
 * y si la base de datos no responde se lee como visitante (nunca un 500
 * por el CTA ni por la landing). No autoriza acceso privado.
 */
export const getPublicSession = cache(async () => {
    if (process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production') {
        return null;
    }
    const requestHeaders = await headers();
    return readSessionWhenCookies(requestHeaders, async () => {
        const auth = await getAuth().catch(() => null);
        return auth ? auth.api.getSession({ headers: requestHeaders }).catch(() => null) : null;
    });
});

/** ¿Hay sesión en una página pública? Mismo criterio para el shell, la
 * metodología y el estado. No autoriza acceso privado. */
export async function isPublicSignedIn(): Promise<boolean> {
    return Boolean((await getPublicSession())?.user);
}
