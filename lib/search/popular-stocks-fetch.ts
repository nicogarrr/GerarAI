import { TIMEOUTS } from '@/lib/constants';
import type { PopularStocksResult } from '@/lib/popular-stocks-loader';

/**
 * Populares del buscador vía route handler GET (/api/search/popular, antes
 * server action en serie tras las secciones del inicio). Módulo mínimo y sin
 * dependencias de servidor: el gatillo eager puede importarlo EN ESTÁTICO
 * para calentar (el import dinámico de finnhub.actions ya no hace falta) sin
 * romper el guard SearchCommand.lazy.
 *
 * Nunca lanza: un fallo HTTP, de sección o de red es {status:'error'} —
 * la caché compartida no lo guarda y la próxima apertura reintenta y avisa.
 * Con tope de 10 s (TIMEOUTS.API_REQUEST, el mismo de las peticiones de API):
 * sin él, un backend colgado dejaba el buscador en «Cargando acciones…»
 * indefinidamente (auditoría 6: más de 23 s); el tope se convierte en
 * {status:'error'} por el catch, como cualquier otro fallo.
 */
export async function fetchPopularStocks(): Promise<PopularStocksResult> {
    try {
        const res = await fetch('/api/search/popular', {
            cache: 'no-store',
            signal: AbortSignal.timeout(TIMEOUTS.API_REQUEST),
        });
        if (!res.ok) return { status: 'error' };
        const body = (await res.json()) as { data: PopularStocksResult; error: string | null };
        if (body.error) return { status: 'error' };
        return body.data;
    } catch {
        return { status: 'error' };
    }
}
