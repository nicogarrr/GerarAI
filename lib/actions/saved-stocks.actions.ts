'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import {
    parseSavedStocksSpec,
    serializeSavedStocksSpec,
} from '@/lib/search/saved-stocks-spec';

type SavedStocksRead =
    | { status: 'loaded'; spec: string }
    | { status: 'empty' }
    | { status: 'unavailable' };

/** Only an authenticated read of an unset field may seed the account. */
export async function getSavedStocksSpec(): Promise<SavedStocksRead> {
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        if (!session?.user?.id) return { status: 'unavailable' };
        const raw = (session.user as { savedStocks?: unknown }).savedStocks;
        if (raw === undefined || raw === null) return { status: 'empty' };
        const parsed = parseSavedStocksSpec(raw);
        return parsed ? { status: 'loaded', spec: serializeSavedStocksSpec(parsed) } : { status: 'unavailable' };
    } catch {
        return { status: 'unavailable' };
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
