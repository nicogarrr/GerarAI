import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getAnalystConsensus, type AnalystTargets } from '@/lib/research/analyst-targets';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/** Consenso de analistas del panel diferido de la ficha: GET propio para
 *  correr EN PARALELO con el resto de lecturas de montaje (las server
 *  actions de un cliente van en serie, medido en prod 8-dic-2026: 7,2s +
 *  1,7s frío). Misma fuente, presupuesto y null honesto que la action. */
async function getHandler(_request: Request, { params }: { params: Promise<{ ticker: string }> }) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const { ticker } = await params;
    if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,32}$/.test(ticker)) {
        return Response.json({ data: null, error: 'invalid_ticker' }, { status: 400, headers: { 'Cache-Control': 'no-store' } });
    }
    return sectionResponse(
        () => getAnalystConsensus(ticker).then((value) => {
            // Mensaje interno (la copia la resuelve el cliente con t() via sectionErrorKey).
            if (!value) throw new Error('analyst targets unavailable');
            return value;
        }),
        null as AnalystTargets | null,
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
