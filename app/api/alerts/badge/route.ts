import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { sectionResponse } from '@/lib/home/section-response';
import { parseOpenAlertsCount, type OpenAlertsCount } from '@/lib/alerts/badge';

/** Conteo ligero de la campana (abiertas por severidad). Sin dato válido
 *  devuelve null: la cabecera no pinta badge en vez de afirmar un 0. */
async function getHandler() {
    await requireAuthenticatedUser();
    return sectionResponse<OpenAlertsCount | null>(
        async () => parseOpenAlertsCount(
            await researchRequest<unknown>('/api/alerts/open-count'),
        ),
        null,
    );
}

export const GET = withAuthErrors(getHandler);
