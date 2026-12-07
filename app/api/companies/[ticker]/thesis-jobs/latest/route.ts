import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getLatestThesisJob, type ThesisJobStatus } from '@/lib/actions/thesis-jobs.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/** Último job de tesis de la ficha: GET propio para correr EN PARALELO con
 *  las demás lecturas de montaje (las server actions de un cliente van en
 *  serie, medido en prod 7-dic-2026). La action valida el ticker y conserva
 *  la misma sesión y el null honesto de «sin job». */
async function getHandler(_request: Request, { params }: { params: Promise<{ ticker: string }> }) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const { ticker } = await params;
    return sectionResponse(() => getLatestThesisJob(ticker), null as ThesisJobStatus | null, timer);
}

export const GET = withAuthErrors(getHandler);
