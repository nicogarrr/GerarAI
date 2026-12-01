import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getResearchThesisTickers } from '@/lib/actions/research.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { withinBudget } from '@/lib/watchlist/read-budget';

/**
 * Tesis guardadas del usuario: UNA query DISTINCT del backend
 * (`/api/companies/thesis-tickers`). El inicio la usa para marcar el paso
 * «Lee una tesis o genera la tuya»; si la lectura falla o tarda más de lo
 * permitido, `tickers: null` es N/D y el paso no se marca.
 */
const THESIS_BUDGET_MS = 1500;

async function getHandler() {
    await requireAuthenticatedUser();
    return sectionResponse(async () => {
        const read = await withinBudget(getResearchThesisTickers(), THESIS_BUDGET_MS);
        return { tickers: read.value };
    }, { tickers: null });
}

export const GET = withAuthErrors(getHandler);
