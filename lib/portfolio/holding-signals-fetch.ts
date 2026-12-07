import type { HoldingSignals } from '@/lib/portfolio/holding-signals';

/**
 * Lectura cliente de las señales de posiciones del inicio (GET
 * /api/home/holding-signals, antes server action en serie tras las demás
 * secciones). Un fallo HTTP o de sección LANZA: el hook degrada a señales
 * vacías, igual que cuando la action rechazaba.
 */
export async function fetchHoldingSignals(symbols: string[]): Promise<HoldingSignals> {
    const params = new URLSearchParams({ symbols: symbols.join(',') });
    const res = await fetch(`/api/home/holding-signals?${params.toString()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`holding_signals_http_${res.status}`);
    const body = (await res.json()) as { data: HoldingSignals; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
