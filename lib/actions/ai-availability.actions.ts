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
    // Proveedor que respondería ahora (primer candidato no pausado de la
    // cadena, p. ej. 'gemini' cuando OpenCode Go está sin cuota). null si
    // no hay cadena o el backend aún no lo declara.
    provider?: string | null;
};

export async function getAiAvailability(feature: AiFeature): Promise<AiAvailability> {
    await requireAuthenticatedUser();
    // Sonda de estado, no una generación: presupuesto corto (8 s) y sin
    // reintento de timeout. Sin esto heredaba el global del motor
    // (15 s + 1 s + reintento de 8 s = hasta 24 s) y bloqueaba páginas
    // que solo querían declarar la pausa al entrar (p. ej. /resumenes).
    // Reintentar tampoco ayuda: el backend no cancela el intento
    // abortado y se apilaría una segunda sonda sobre un motor lento.
    return researchRequest<AiAvailability>(
        `/api/settings/llm/availability?feature=${encodeURIComponent(feature)}`,
        { cache: 'no-store', fast: true, retryOnTimeout: false },
    );
}
