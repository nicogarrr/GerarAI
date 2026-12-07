import type { AiAvailability, AiFeature } from '@/lib/actions/ai-availability.actions';

/**
 * Disponibilidad de una función de IA (GET /api/ai/availability, antes server
 * action en serie en la cadena de montaje de la ficha). Un fallo HTTP o de
 * sección LANZA: el hook marca «no se pudo comprobar», igual que cuando la
 * action rechazaba.
 */
export async function fetchAiAvailability(feature: AiFeature): Promise<AiAvailability> {
    const res = await fetch(`/api/ai/availability?feature=${encodeURIComponent(feature)}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`ai_availability_http_${res.status}`);
    const body = (await res.json()) as { data: AiAvailability | null; error: string | null };
    if (body.error || body.data === null) throw new Error(body.error ?? 'ai_availability_empty');
    return body.data;
}
