import type { HomeAttentionState } from '@/lib/overview/home-attention';

const ATTENTION_TIMEOUT_MS = 20_000;

/**
 * Lectura cliente de la sección Atención del inicio (GET /api/home/attention,
 * antes server action en serie tras las demás secciones). Un fallo HTTP o de
 * sección LANZA: la tarjeta degrada a «no disponible» con reintento, igual
 * que cuando la action rechazaba.
 */
export async function fetchHomeAttention(): Promise<HomeAttentionState> {
    const res = await fetch('/api/home/attention', { cache: 'no-store', signal: AbortSignal.timeout(ATTENTION_TIMEOUT_MS) });
    if (!res.ok) throw new Error(`home_attention_http_${res.status}`);
    const body = (await res.json()) as { data: HomeAttentionState; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
