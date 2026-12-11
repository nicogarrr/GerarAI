import 'server-only';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

type CompanySnapshot = components['schemas']['CompanySnapshotOut'];

/** Same read as the company page, with no automatic requests on top of the fallback budget. */
export async function readVisibleSnapshotFallback(ticker: string, signal: AbortSignal, timeoutMs: number): Promise<CompanySnapshot | null> {
    const snapshot = await researchRequest<CompanySnapshot>(`/api/companies/${encodeURIComponent(ticker)}/snapshot`, {
        signal, timeoutMs, cache: 'no-store', retryOnTimeout: false, retryOnRateLimit: false,
    });
    // A short or malformed response is not a recovered full snapshot.
    if (!snapshot?.company || !snapshot.counts || !snapshot.research_health || !snapshot.valuation_summary) return null;
    return snapshot;
}
