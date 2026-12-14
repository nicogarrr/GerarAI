'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { parseViewPrefsSpec, serializeViewPrefsSpec } from '@/lib/ui/view-prefs-spec';

/**
 * Preferencias de vista en la cuenta (P2.6): columnas/filtros viajan en
 * el documento de usuario como `savedStocks`. Sin sesión o con spec
 * ilegible se devuelve null y el cliente sigue solo con localStorage:
 * la sincronización es una ayuda, nunca un bloqueo.
 */
export async function getViewPrefsSpec(): Promise<string | null> {
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        const raw = (session?.user as { viewPrefs?: unknown } | undefined)?.viewPrefs;
        const parsed = parseViewPrefsSpec(raw);
        return parsed ? serializeViewPrefsSpec(parsed) : null;
    } catch {
        return null;
    }
}

export async function updateViewPrefsSpec(raw: string): Promise<{ ok: boolean }> {
    const parsed = parseViewPrefsSpec(raw);
    if (!parsed) return { ok: false };
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        if (!session?.user?.id) return { ok: false };
        await callAuthEndpoint('/update-user', { viewPrefs: serializeViewPrefsSpec(parsed) });
        return { ok: true };
    } catch {
        return { ok: false };
    }
}
