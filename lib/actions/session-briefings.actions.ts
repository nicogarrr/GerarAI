'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';

export type SessionBriefingPreference = {
    available: boolean;
    enabled: boolean;
};

/** GET /api/alerts/session-briefings. available es false si el flag está apagado. */
export async function getSessionBriefingPreference(): Promise<SessionBriefingPreference> {
    await requireAuthenticatedUser();
    return researchRequest<SessionBriefingPreference>('/api/alerts/session-briefings');
}

/** PUT /api/alerts/session-briefings. Con el flag apagado el servidor no guarda nada. */
export async function setSessionBriefingPreference(enabled: boolean): Promise<SessionBriefingPreference> {
    await requireAuthenticatedUser();
    return researchRequest<SessionBriefingPreference>('/api/alerts/session-briefings', {
        method: 'PUT',
        body: jsonBody({ enabled: Boolean(enabled) }),
    });
}
