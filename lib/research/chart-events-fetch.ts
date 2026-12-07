import type { ChartEvents } from '@/lib/actions/price-events.actions';

/**
 * Eventos del tramo visible del gráfico de la ficha (GET
 * /api/companies/[ticker]/chart-events, antes server action en serie en la
 * cadena de montaje). Un fallo HTTP o de sección LANZA: el gráfico se queda
 * sin eventos ni avisos, igual que cuando la action rechazaba.
 */
export async function fetchChartEvents(ticker: string, desde: string, hasta: string): Promise<ChartEvents> {
    const params = new URLSearchParams({ desde, hasta });
    const res = await fetch(`/api/companies/${encodeURIComponent(ticker)}/chart-events?${params.toString()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`chart_events_http_${res.status}`);
    const body = (await res.json()) as { data: ChartEvents; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
