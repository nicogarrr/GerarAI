import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { sectionResponse } from '@/lib/home/section-response';
import type { OpenAlertsCount } from '@/lib/alerts/badge';
import { getOpenAlertsCount } from '@/lib/alerts/open-count';

/** Conteo de la campana (abiertas por severidad). Sin dato válido
 *  devuelve null: la cabecera no pinta badge en vez de afirmar un 0.
 *  Misma lectura y caché que Inicio (getOpenAlertsCount): una sola
 *  fuente canónica para campana, Inicio y bandeja. */
async function getHandler() {
    const { id } = await requireAuthenticatedUser();
    return sectionResponse<OpenAlertsCount | null>(
        () => getOpenAlertsCount(id),
        null,
    );
}

export const GET = withAuthErrors(getHandler);
