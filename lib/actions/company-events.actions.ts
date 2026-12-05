'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import type { CompanyEventsData, CompanyEventsHub, CompanyFilingsData, CompanyResultsMaterials } from '@/lib/research/company-events';

/**
 * Eventos de resultados e índice de filings de la empresa (endpoints ya existentes del motor).
 * Nunca lanza: una fuente caída es null y el panel lo dice, no lo esconde.
 */
export async function getCompanyEventsHub(ticker: string): Promise<CompanyEventsHub> {
    await requireAuthenticatedUser();
    const symbol = ticker.trim().toUpperCase();
    if (!/^[A-Z0-9.^-]{1,24}$/.test(symbol)) return { events: null, filings: null, materials: null };
    const path = encodeURIComponent(symbol);
    const [events, filings, materials] = await Promise.all([
        researchRequest<CompanyEventsData>(`/api/companies/${path}/events`, { timeoutMs: 20000 }).catch(() => null),
        researchRequest<CompanyFilingsData>(`/api/companies/${path}/filings`, { timeoutMs: 20000 }).catch(() => null),
        // El motor corta a 12 s con parcial; el cliente espera algo más para recibirlo.
        researchRequest<CompanyResultsMaterials>(`/api/companies/${path}/results-materials?limit=6`, { timeoutMs: 20000 }).catch(() => null),
    ]);
    return { events, filings, materials };
}
