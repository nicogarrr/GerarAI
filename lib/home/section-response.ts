import { NextResponse } from 'next/server';
import { sectionErrorKey } from '@/lib/section-error';
import { AppError } from '@/lib/types/errors';
import type { ServerTimer } from '@/lib/home/server-timing';

/**
 * Respuesta JSON {data, error} de una sección del inicio.
 *
 * Cada sección tiene su route handler propio (app/api/home/*) porque las
 * server actions de un cliente se ejecutan en SERIE y un único POST
 * agrupado devolvía las tres secciones a la vez: la más rápida esperaba a
 * la más lenta (medido en prod, 11-nov-2026: cartera lista a los 64 ms,
 * respuesta a los 344 ms por la watchlist). Con fetch paralelos cada
 * sección pinta en cuanto llega y un fallo se queda en su sección (misma
 * clave genérica por categoría que antes; el texto lo resuelve el cliente
 * con t()).
 */
export async function sectionResponse<T>(
    read: () => Promise<T>,
    fallback: T,
    timer?: ServerTimer,
    options?: { preserveForbiddenStatus?: boolean },
): Promise<NextResponse> {
    // Con `timer` la lectura se mide como `data` y la cabecera Server-Timing se
    // añade al final (solo observabilidad: cuerpo y estado no cambian).
    const timed = timer ? () => timer.measure('data', read) : read;
    const build = (body: { data: T; error: string | null }, status = 200) => {
        const headers: Record<string, string> = { 'Cache-Control': 'no-store' };
        if (timer) headers['Server-Timing'] = timer.header();
        return NextResponse.json(body, { headers, status });
    };
    try {
        return build({ data: await timed(), error: null });
    } catch (error) {
        if (options?.preserveForbiddenStatus && error instanceof AppError && error.statusCode === 403) {
            return build({ data: fallback, error: 'ui.sectionError.session' }, error.statusCode);
        }
        return build({ data: fallback, error: sectionErrorKey(error) });
    }
}
