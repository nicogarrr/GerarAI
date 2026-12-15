import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { sectionResponse } from '@/lib/home/section-response';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import { parseOpenAlertsCount, type OpenAlertsCount } from '@/lib/alerts/badge';

/** Conteo de la campana (abiertas por severidad). Sin dato válido
 *  devuelve null: la cabecera no pinta badge en vez de afirmar un 0.
 *  Misma caché corta por usuario que la bandeja (15 s, single-flight):
 *  el open-count tria todas las abiertas igual que el inbox, y pedirlo
 *  sin compartir vuelo en cada foco/minuto multiplicaba esa proyección
 *  contra el motor. Al actuar sobre una alerta o regla, la invalidación
 *  por prefijo de alerts.actions tira también esta clave. */
async function getHandler() {
    const { id } = await requireAuthenticatedUser();
    return sectionResponse<OpenAlertsCount | null>(
        () => cachedFetch(
            `alerts:user:${id}:open-count`,
            async () => parseOpenAlertsCount(
                await researchRequest<unknown>('/api/alerts/open-count'),
            ),
            15,
        ),
        null,
    );
}

export const GET = withAuthErrors(getHandler);
