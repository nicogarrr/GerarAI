'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

/** Vista pública de una fuente: nunca la clave, solo configured + last4. */
export type DataProviderView = {
    provider_id: string;
    name: string;
    auth_location: string;
    license_note: string | null;
    requires_secret?: boolean;
    api_key_configured: boolean;
    api_key_last4: string | null;
    api_secret_configured?: boolean;
    api_secret_last4?: string | null;
    categories?: string[];
};

export type DataProvidersList = { providers: DataProviderView[] };

/** GET /api/settings/providers: estado de las fuentes del espacio firmado. */
export async function getDataProviders(): Promise<DataProvidersList> {
    await requireAuthenticatedUser();
    return researchRequest<DataProvidersList>('/api/settings/providers', { cache: 'no-store' });
}

/**
 * PUT /api/settings/providers/{id}: guarda la clave cifrada del espacio.
 * Guardar no verifica la clave contra el proveedor ni programa tareas.
 */
export async function saveDataProviderKey(
    providerId: string,
    apiKey: string,
    apiSecret?: string,
): Promise<DataProviderView> {
    await requireAuthenticatedUser();
    return researchRequest<DataProviderView>(
        `/api/settings/providers/${encodeURIComponent(providerId)}`,
        {
            method: 'PUT',
            body: JSON.stringify({
                api_key: apiKey,
                ...(apiSecret ? { api_secret: apiSecret } : {}),
            }),
        },
    );
}

/** DELETE /api/settings/providers/{id}: borra la clave guardada aquí. */
export async function deleteDataProviderKey(providerId: string): Promise<DataProviderView> {
    await requireAuthenticatedUser();
    return researchRequest<DataProviderView>(
        `/api/settings/providers/${encodeURIComponent(providerId)}`,
        { method: 'DELETE' },
    );
}

export type DataProviderProbe = { provider_id: string; status: 'ok' | 'invalid' | 'quota' | 'plan' | 'unreachable' | 'not_configured' };

/** POST /api/settings/providers/{id}/probe: comprueba la clave guardada. */
export async function probeDataProviderKey(providerId: string): Promise<DataProviderProbe> {
    await requireAuthenticatedUser();
    return researchRequest<DataProviderProbe>(
        `/api/settings/providers/${encodeURIComponent(providerId)}/probe`,
        { method: 'POST', body: JSON.stringify({}) },
    );
}
