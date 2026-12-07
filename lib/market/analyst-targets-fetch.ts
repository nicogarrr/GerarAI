import type { AnalystTargetsBatchItem, ListingAnalystTargets } from '@/lib/actions/analyst-targets.actions';

/**
 * Lote de consenso de analistas de las listas (GET /api/market/analyst-targets,
 * antes server action en serie tras el resto de lecturas de montaje). Las
 * claves SYM:QUOTE del batching cliente viajan tal cual en `items` y el mapa
 * vuelve con las mismas claves. Un fallo HTTP o de sección LANZA: requestCache
 * descarta la promesa y la próxima ráfaga reintenta; la línea pinta N/D,
 * igual que cuando la action rechazaba.
 */
export async function fetchListingAnalystTargetsBatch(
    items: AnalystTargetsBatchItem[],
): Promise<Record<string, ListingAnalystTargets | null>> {
    const keys = items.map((item) => `${item.symbol}:${item.quoteSymbol ?? ''}`);
    const params = new URLSearchParams({ items: keys.join(',') });
    const res = await fetch(`/api/market/analyst-targets?${params.toString()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`analyst_targets_http_${res.status}`);
    const body = (await res.json()) as { data: Record<string, ListingAnalystTargets | null>; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
