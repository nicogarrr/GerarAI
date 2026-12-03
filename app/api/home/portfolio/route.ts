import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getPortfolioSummary, type PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/** Sección Cartera del inicio: responde en cuanto el resumen está (la más rápida). */
async function getHandler() {
    const timer = createServerTimer();
    const user = await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(() => getPortfolioSummary(user.id), null as PortfolioSummary | null, timer);
}

export const GET = withAuthErrors(getHandler);
