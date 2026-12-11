import { HOME_SECTION_TIMEOUT_MS } from '@/lib/home/read-section';
import type { HoldingSignalsWithFailures } from '@/lib/portfolio/holding-signals';

/**
 * Lectura cliente de las señales de posiciones del inicio (GET
 * /api/home/holding-signals, antes server action en serie tras las demás
 * secciones). Un fallo HTTP o de sección LANZA: el hook degrada a señales
 * vacías, igual que cuando la action rechazaba.
 */
export async function fetchHoldingSignals(symbols: string[]): Promise<HoldingSignalsWithFailures> {
    const params = new URLSearchParams({ symbols: symbols.join(',') });
    // Plazo compartido con las demás secciones del inicio: sin signal un
    // fetch colgado no resuelve nunca y el panel gira sin fin.
    const res = await fetch(`/api/home/holding-signals?${params.toString()}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(HOME_SECTION_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`holding_signals_http_${res.status}`);
    const body = (await res.json()) as { data: HoldingSignalsWithFailures; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
