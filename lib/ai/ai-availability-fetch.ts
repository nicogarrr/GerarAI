import type { AiAvailability, AiFeature } from '@/lib/actions/ai-availability.actions';

/**
 * Presupuesto de la comprobación de disponibilidad: sin timeout, un
 * /api/ai/availability colgado dejaba «Comprobando disponibilidad de IA…»
 * para siempre y el botón «Volver a comprobar» deshabilitado (auditoría 6,
 * hallazgo 9). 10 s bastan: es una lectura de estado, no una generación.
 */
const AI_AVAILABILITY_TIMEOUT_MS = 10_000;

/**
 * Disponibilidad de una función de IA (GET /api/ai/availability, antes server
 * action en serie en la cadena de montaje de la ficha). Un fallo HTTP o de
 * sección LANZA: el hook marca «no se pudo comprobar», igual que cuando la
 * action rechazaba.
 */
export async function fetchAiAvailability(feature: AiFeature): Promise<AiAvailability> {
    const res = await fetch(`/api/ai/availability?feature=${encodeURIComponent(feature)}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(AI_AVAILABILITY_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`ai_availability_http_${res.status}`);
    const body = (await res.json()) as { data: AiAvailability | null; error: string | null };
    if (body.error || !body.data) throw new Error(body.error ?? 'ai_availability_empty');
    const { data } = body;
    const expectedCanStart = data.state === 'unverified' || data.state === 'degraded' ? true
        : data.state === 'off' || data.state === 'paused' ? false : null;
    if (data.feature !== feature || expectedCanStart === null || data.can_start !== expectedCanStart) {
        throw new Error('ai_availability_invalid');
    }
    // resets_at es opcional en el cuerpo (el backend solo lo rellena en
    // pausa por cuota/pago cuando conoce la fecha): normalizar a null.
    return {
        ...data,
        resets_at: typeof data.resets_at === 'string' ? data.resets_at : null,
        provider: typeof data.provider === 'string' && data.provider ? data.provider : null,
    };
}
