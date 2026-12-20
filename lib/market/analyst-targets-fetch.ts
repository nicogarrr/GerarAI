import type { AnalystTargetsBatchItem, ListingAnalystTargets } from '@/lib/actions/analyst-targets.actions';

/**
 * Lote de consenso de analistas de las listas (GET /api/market/analyst-targets,
 * antes server action en serie tras el resto de lecturas de montaje). Las
 * claves SYM:QUOTE del batching cliente viajan tal cual en `items` y el mapa
 * vuelve con las mismas claves. Un fallo HTTP o de sección LANZA: requestCache
 * descarta la promesa y la próxima ráfaga reintenta; la línea pinta N/D,
 * igual que cuando la action rechazaba.
 */
/**
 * Techo de espera del lote de objetivos (auditoría 7, hallazgo 6): sin
 * timeout, un backend colgado dejaba la columna «OBJ. ANALISTAS» de
 * Cartera en «Cargando…» para siempre (la promesa nunca se resolvía ni
 * rechazaba y requestCache la retenía como pendiente). Con timeout, el
 * fetch aborta, requestCache descarta la promesa y AnalystTargetLine
 * resuelve a N/D con su motivo, como en cualquier otro fallo.
 */
export const ANALYST_TARGETS_BATCH_TIMEOUT_MS = 8_000;

export async function fetchListingAnalystTargetsBatch(
    items: AnalystTargetsBatchItem[],
): Promise<Record<string, ListingAnalystTargets | null>> {
    // '-' = sin listado verificado (null explícito: no consultar);
    // '' = resolver en servidor. Colapsar ambos retenía el lote tras
    // el basics agregado y empujaba el consenso al aborto de 8 s.
    const keys = items.map((item) => `${item.symbol}:${item.quoteSymbol === undefined ? '' : item.quoteSymbol === null ? '-' : item.quoteSymbol}`);
    const params = new URLSearchParams({ items: keys.join(',') });
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), ANALYST_TARGETS_BATCH_TIMEOUT_MS);
    try {
        const res = await fetch(`/api/market/analyst-targets?${params.toString()}`, { cache: 'no-store', signal: controller.signal });
        if (!res.ok) throw new Error(`analyst_targets_http_${res.status}`);
        const body = (await res.json()) as { data: Record<string, ListingAnalystTargets | null>; error: string | null };
        if (body.error) throw new Error(body.error);
        return body.data;
    } catch (error) {
        if (controller.signal.aborted) {
            throw new Error('analyst_targets_timeout');
        }
        throw error;
    } finally {
        clearTimeout(timer);
    }
}
