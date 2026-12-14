'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import {
    parseDiferenciadoresSpec,
    serializeDiferenciadoresSpec,
} from '@/lib/diferenciadores/persistencia';

/**
 * Estado P13 en la cuenta (objetivos del gemelo + diario manual): viaja en
 * el documento de usuario como `savedStocks`/`viewPrefs`. Sin sesión o con
 * spec ilegible se devuelve null y la página trabaja solo con los datos
 * del backend: la persistencia es una ayuda, nunca un bloqueo.
 */
export async function getDiferenciadoresSpec(): Promise<string | null> {
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        const raw = (session?.user as { diferenciadores?: unknown } | undefined)?.diferenciadores;
        const parsed = parseDiferenciadoresSpec(raw);
        return parsed ? serializeDiferenciadoresSpec(parsed) : null;
    } catch {
        return null;
    }
}

export async function updateDiferenciadoresSpec(raw: string): Promise<{ ok: boolean }> {
    const parsed = parseDiferenciadoresSpec(raw);
    if (!parsed) return { ok: false };
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        if (!session?.user?.id) return { ok: false };
        await callAuthEndpoint('/update-user', { diferenciadores: serializeDiferenciadoresSpec(parsed) });
        return { ok: true };
    } catch {
        return { ok: false };
    }
}
