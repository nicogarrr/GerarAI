import { headers } from 'next/headers';

import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { getAuth } from '@/lib/better-auth/auth';

/**
 * ¿Hay sesión en una página pública? Mismo criterio para el shell, la
 * metodología y el estado: sin cookie de sesión no se paga la validación,
 * y si la base de datos no responde la página pública se sigue leyendo
 * como visitante (nunca un 500 por el CTA). No autoriza acceso privado.
 */
export async function isPublicSignedIn(): Promise<boolean> {
    if (process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production') {
        return false;
    }
    const requestHeaders = await headers();
    const session = await readSessionWhenCookies(requestHeaders, async () => {
        const auth = await getAuth().catch(() => null);
        return auth ? auth.api.getSession({ headers: requestHeaders }).catch(() => null) : null;
    });
    return Boolean(session?.user);
}
