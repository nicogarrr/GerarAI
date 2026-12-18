import type { ExtendedQuote } from '@/lib/market/extended-quote';

/**
 * Lote pre/post-mercado de las listas (GET /api/market/extended-quotes, antes
 * server action en serie tras el resto de lecturas de montaje). Un fallo HTTP
 * o de sección LANZA: requestCache descarta la promesa y la próxima ráfaga
 * reintenta; la línea no pinta nada hasta tener dato, igual que cuando la
 * action rechazaba.
 *
 * Plazo cliente de 12 s: supera el peor caso del servidor (lote con
 * concurrencia acotada y plazo total de 8 s en getExtendedQuotes, más
 * auth/serialización) y solo corta un Next/proxy colgado, que sin signal
 * dejaba la promesa de requestCache pendiente para siempre y sin
 * reintento posible. Antes eran 25 s porque el lote lanzaba hasta 100
 * símbolos en paralelo con reintento tras timeout (15 + 1 + 8 s).
 * Mismo criterio que ai-availability-fetch / holding-signals-fetch.
 */
const EXTENDED_QUOTES_TIMEOUT_MS = 12_000;
export async function fetchExtendedQuotes(symbols: string[]): Promise<Record<string, ExtendedQuote | null>> {
    const params = new URLSearchParams({ symbols: symbols.join(',') });
    const res = await fetch(`/api/market/extended-quotes?${params.toString()}`, { cache: 'no-store', signal: AbortSignal.timeout(EXTENDED_QUOTES_TIMEOUT_MS) });
    if (!res.ok) throw new Error(`extended_quotes_http_${res.status}`);
    const body = (await res.json()) as { data: Record<string, ExtendedQuote | null>; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
