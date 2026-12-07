import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getHomeAttention } from '@/lib/actions/home-attention.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { HomeAttentionState } from '@/lib/overview/home-attention';

const FALLBACK: HomeAttentionState = {
    thesis: { unavailable: true, items: [] },
    dca: { unavailable: true, items: [] },
};

/** Sección Atención del inicio: GET propio para correr EN PARALELO con las
 *  demás secciones (las server actions de un cliente van en serie: la cadena
 *  del inicio sumaba ~3,9 s medidos en prod, 7-dic-2026). Misma sesión y
 *  misma degradación por mitades que la action original. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(() => getHomeAttention(), FALLBACK, timer);
}

export const GET = withAuthErrors(getHandler);
