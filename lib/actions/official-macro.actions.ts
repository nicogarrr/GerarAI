'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { OFFICIAL_MACRO_PROVIDERS, officialMacroProviders, officialMacroRows } from '@/lib/free-sources/official-macro';

export async function getOfficialMacroForHorizon(horizon: unknown) {
    // Before auth and before contacting the backend there is no work for an
    // ineligible display. An eligible display still requires a real session.
    const planned = officialMacroProviders(horizon, process.env);
    if (!planned.length) return [];
    const user = await requireAuthenticatedUser();
    const allowed = officialMacroProviders(user.tradingHorizon, process.env);
    if (!allowed.length) return [];
    const parts = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit',
    }).formatToParts();
    const cell = (type: Intl.DateTimeFormatPartTypes) => parts.find(p => p.type === type)?.value;
    const today = `${cell('year')}-${cell('month')}-${cell('day')}`;
    return Promise.all(allowed.map(async (provider) => {
        const { path, attribution, url } = OFFICIAL_MACRO_PROVIDERS[provider];
        const payload = await researchRequest<unknown>(path, {
            timeoutMs: 4000, retryOnRateLimit: false, retryOnTimeout: false,
        }).catch(() => null);
        return { provider, attribution, url, items: officialMacroRows(provider, payload, today) };
    }));
}
