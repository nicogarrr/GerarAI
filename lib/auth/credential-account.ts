import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';

/**
 * Cuentas OAuth sin contraseña (PAS-01, auditoría 2026-12-15).
 *
 * Quien entra solo con Google/GitHub no tiene cuenta `credential` en
 * better-auth: no puede verificar una contraseña que nunca tuvo, así que
 * borrar la cuenta, «cambiar» la contraseña y activar 2FA quedaban
 * bloqueados pidiendo esa contraseña imposible.
 *
 * La reautenticación equivalente es una sesión RECIENTE creada por el
 * proveedor: si el login OAuth fue hace menos de 15 minutos, esa prueba
 * sustituye a la contraseña para crear una (setPassword server-side) o
 * para borrar la cuenta. Con una sesión vieja se pide salir y volver a
 * entrar con el proveedor; nunca se acepta la sesión de 7 días como
 * prueba para operaciones destructivas.
 */
export const OAUTH_REAUTH_MAX_AGE_MS = 15 * 60_000;

export type CredentialState = {
    /** true si existe cuenta credential (contraseña propia). */
    hasPassword: boolean;
    /** Proveedores vinculados (google, github, credential…). */
    providers: string[];
    /** La sesión actual se creó hace <= OAUTH_REAUTH_MAX_AGE_MS. */
    sessionFresh: boolean;
};

export function isFreshSession(
    createdAt: Date | string | number | null | undefined,
    nowMs: number = Date.now(),
): boolean {
    if (createdAt === null || createdAt === undefined) return false;
    const createdMs = createdAt instanceof Date
        ? createdAt.getTime()
        : typeof createdAt === 'number'
            ? createdAt
            : Date.parse(createdAt);
    if (!Number.isFinite(createdMs)) return false;
    const age = nowMs - createdMs;
    // Un createdAt en el futuro (reloj desajustado) no es prueba de nada.
    return age >= 0 && age <= OAUTH_REAUTH_MAX_AGE_MS;
}

/**
 * Estado credential de la sesión actual, o null si no se puede saber
 * (sin sesión, better-auth caído, API no disponible). Null = fail-closed:
 * quien llama debe comportarse como hasta ahora (pedir contraseña) y
 * nunca abrir el camino OAuth sin prueba.
 */
export async function getCredentialState(): Promise<CredentialState | null> {
    try {
        const auth = await getAuth();
        const requestHeaders = await headers();
        const session = await auth.api.getSession({ headers: requestHeaders });
        if (!session?.user?.id) return null;
        const accounts = await auth.api.listUserAccounts({ headers: requestHeaders });
        const providers = (accounts ?? [])
            .map((account) => account?.providerId)
            .filter((providerId): providerId is string => typeof providerId === 'string');
        return {
            hasPassword: providers.includes('credential'),
            providers,
            sessionFresh: isFreshSession(
                (session.session as { createdAt?: Date | string } | undefined)?.createdAt,
            ),
        };
    } catch {
        return null;
    }
}
