import type { ExtendedQuote } from '@/lib/market/extended-quote';

/**
 * Lote pre/post-mercado de las listas (GET /api/market/extended-quotes, antes
 * server action en serie tras el resto de lecturas de montaje). Un fallo HTTP
 * o de sección LANZA: requestCache descarta la promesa y la próxima ráfaga
 * reintenta; la línea no pinta nada hasta tener dato, igual que cuando la
 * action rechazaba.
 */
export async function fetchExtendedQuotes(symbols: string[]): Promise<Record<string, ExtendedQuote | null>> {
    const params = new URLSearchParams({ symbols: symbols.join(',') });
    const res = await fetch(`/api/market/extended-quotes?${params.toString()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`extended_quotes_http_${res.status}`);
    const body = (await res.json()) as { data: Record<string, ExtendedQuote | null>; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
