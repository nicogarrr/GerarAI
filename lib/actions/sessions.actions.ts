'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';

/**
 * Sesiones y dispositivos de la cuenta.
 *
 * Better Auth identifica cada sesion por su token, que es un secreto portador:
 * nunca viaja al navegador. La UI trabaja con el `id` de sesion y el servidor
 * resuelve el token de la sesion PROPIA que se quiere revocar listando las del
 * usuario firmado; un id ajeno simplemente no aparece en esa lista.
 */

export type AccountSession = {
    id: string;
    createdAt: string | null;
    updatedAt: string | null;
    expiresAt: string | null;
    ipAddress: string | null;
    userAgent: string | null;
    current: boolean;
};

export type SessionsResult = {
    success: boolean;
    message: string;
    sessions: AccountSession[];
    refreshPending?: true;
};

type RawSession = {
    id?: unknown;
    token?: unknown;
    createdAt?: unknown;
    updatedAt?: unknown;
    expiresAt?: unknown;
    ipAddress?: unknown;
    userAgent?: unknown;
};

function iso(value: unknown): string | null {
    if (value instanceof Date) return value.toISOString();
    return typeof value === 'string' && value ? value : null;
}

async function ownSessions(): Promise<{ raw: RawSession[]; currentToken: string | null }> {
    const auth = await getAuth();
    const requestHeaders = await headers();
    const [listed, current] = await Promise.all([
        auth.api.listSessions({ headers: requestHeaders }),
        auth.api.getSession({ headers: requestHeaders }),
    ]);
    const raw = (Array.isArray(listed) ? listed : []) as RawSession[];
    const token = (current?.session as RawSession | undefined)?.token;
    return { raw, currentToken: typeof token === 'string' ? token : null };
}

export async function listAccountSessions(): Promise<SessionsResult> {
    try {
        await requireAuthenticatedUser();
        const { raw, currentToken } = await ownSessions();
        const sessions = raw
            .filter((s) => typeof s.id === 'string')
            .map((s) => ({
                id: s.id as string,
                createdAt: iso(s.createdAt),
                updatedAt: iso(s.updatedAt),
                expiresAt: iso(s.expiresAt),
                ipAddress: typeof s.ipAddress === 'string' ? s.ipAddress : null,
                userAgent: typeof s.userAgent === 'string' ? s.userAgent : null,
                current: currentToken !== null && s.token === currentToken,
            }))
            .sort((a, b) => (b.updatedAt ?? '').localeCompare(a.updatedAt ?? ''));
        return { success: true, message: '', sessions };
    } catch (error) {
        console.error('listAccountSessions failed:', error instanceof Error ? error.name : 'unknown');
        return {
            success: false,
            message: 'No se pudieron cargar las sesiones. Inténtalo de nuevo.',
            sessions: [],
        };
    }
}

async function refreshAfterRevocation(message: string): Promise<SessionsResult> {
    const refreshed = await listAccountSessions();
    if (!refreshed.success) return { success: true, message, sessions: [], refreshPending: true };
    return { ...refreshed, message };
}

export async function revokeAccountSession(sessionId: string): Promise<SessionsResult> {
    await requireAuthenticatedUser();
    try {
        const { raw, currentToken } = await ownSessions();
        const target = raw.find((s) => s.id === sessionId);
        if (!target || typeof target.token !== 'string') {
            return {
                success: false,
                message: 'Esa sesión ya no existe.',
                sessions: (await listAccountSessions()).sessions,
            };
        }
        if (currentToken !== null && target.token === currentToken) {
            return {
                success: false,
                message: 'Es tu sesión actual: cierra sesión para terminarla.',
                sessions: (await listAccountSessions()).sessions,
            };
        }
        const auth = await getAuth();
        const result = await auth.api.revokeSession({
            headers: await headers(),
            body: { token: target.token },
        });
        if (result.status !== true) throw new Error('Session revocation not confirmed');
        return await refreshAfterRevocation('Sesión cerrada.');
    } catch (error) {
        console.error('revokeAccountSession failed:', error instanceof Error ? error.name : 'unknown');
        return {
            success: false,
            message: 'No se pudo cerrar la sesión. Inténtalo de nuevo.',
            sessions: [],
        };
    }
}

export async function revokeOtherAccountSessions(): Promise<SessionsResult> {
    await requireAuthenticatedUser();
    try {
        const auth = await getAuth();
        const result = await auth.api.revokeOtherSessions({ headers: await headers() });
        if (result.status !== true) throw new Error('Session revocation not confirmed');
        return await refreshAfterRevocation('Se han cerrado las demás sesiones.');
    } catch (error) {
        console.error('revokeOtherAccountSessions failed:', error instanceof Error ? error.name : 'unknown');
        return {
            success: false,
            message: 'No se pudieron cerrar las demás sesiones. Inténtalo de nuevo.',
            sessions: [],
        };
    }
}
