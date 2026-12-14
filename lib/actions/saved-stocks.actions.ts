'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import {
    parseSavedStocksSpec,
    serializeSavedStocksSpec,
} from '@/lib/search/saved-stocks-spec';

/**
 * Favoritos/recientes/comparador en la cuenta (P2.5): la spec viaja en el
 * documento de usuario como `homeLayout`. Sin sesión o con spec ilegible
 * se devuelve null y el cliente sigue solo con localStorage: la
 * sincronización es una ayuda, nunca un bloqueo.
 */
export async function getSavedStocksSpec(): Promise<string | null> {
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        const raw = (session?.user as { savedStocks?: unknown } | undefined)?.savedStocks;
        const parsed = parseSavedStocksSpec(raw);
        return parsed ? serializeSavedStocksSpec(parsed) : null;
    } catch {
        return null;
    }
}

export async function updateSavedStocksSpec(raw: string): Promise<{ ok: boolean }> {
    const parsed = parseSavedStocksSpec(raw);
    if (!parsed) return { ok: false };
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        if (!session?.user?.id) return { ok: false };
        await callAuthEndpoint('/update-user', { savedStocks: serializeSavedStocksSpec(parsed) });
        return { ok: true };
    } catch {
        return { ok: false };
    }
}
