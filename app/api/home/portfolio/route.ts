import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    getPortfolioSummary,
    getPortfolioTearsheet,
    type PortfolioSummary,
} from '@/lib/actions/portfolio.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/**
 * Sección Cartera del inicio: resumen + rentabilidad titular MWRR/XIRR del
 * mismo tearsheet que Cartera (una sola cifra titular en ambas pantallas).
 * El tearsheet es tolerante: si falla, el resumen llega igual y el titular
 * va a null («—» con su motivo), nunca a la ganancia sobre coste. El
 * motivo (`reason`/`days`) viaja con la cifra: sin él Inicio pintaba un
 * «—» mudo mientras Cartera explicaba la ausencia.
 */
async function getHandler() {
    const timer = createServerTimer();
    const user = await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(async () => {
        const [summary, tearsheet] = await Promise.all([
            getPortfolioSummary(user.id),
            getPortfolioTearsheet(user.id),
        ]);
        const performance = tearsheet?.performance ?? null;
        return {
            ...summary,
            headlineReturn: performance
                ? {
                    xirr: performance.mwrr_xirr ?? null,
                    startDate: performance.start_date ?? null,
                    endDate: performance.end_date ?? null,
                    reason: performance.reason ?? null,
                    days: performance.days ?? null,
                }
                : null,
        };
    }, null as PortfolioSummary | null, timer);
}

export const GET = withAuthErrors(getHandler);
