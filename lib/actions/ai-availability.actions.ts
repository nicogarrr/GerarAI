'use server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

export type AiFeature = 'chat' | 'thesis' | 'analysis' | 'debate';
export type AiAvailability = {
    feature: AiFeature;
    state: 'off' | 'paused' | 'degraded' | 'unverified';
    can_start: boolean;
    reason: 'disabled' | 'payment' | 'quota' | 'origin' | 'fallback' | 'not_probed';
    retry_after_seconds: number | null;
    // Fecha real de renovación de la cuota semanal de Go (ISO UTC), solo
    // cuando la pausa es por cuota/pago y el backend la conoce (A13-H1).
    // null = no disponible: el aviso usa la espera del breaker.
    resets_at: string | null;
};

export async function getAiAvailability(feature: AiFeature): Promise<AiAvailability> {
    await requireAuthenticatedUser();
    return researchRequest<AiAvailability>(`/api/settings/llm/availability?feature=${encodeURIComponent(feature)}`, { cache: 'no-store' });
}
