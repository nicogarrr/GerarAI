import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getChartEvents, type ChartEvents } from '@/lib/actions/price-events.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { NextRequest } from 'next/server';

const EMPTY_EVENTS: ChartEvents = {
    events: [],
    averageCost: null,
    averageCostCurrency: null,
    firstBuyDate: null,
    holdingNotice: null,
    eventsNotice: null,
    target: null,
    targetCurrency: null,
    fairValue: null,
};

/** Eventos del tramo visible del gráfico de la ficha: GET propio para correr
 *  EN PARALELO con las demás lecturas de montaje (las server actions de un
 *  cliente van en serie, medido en prod 7-dic-2026). La action valida ticker
 *  y rango (lanza → vacío honesto con clave genérica) y conserva los avisos
 *  de calidad del dato traducidos. */
async function getHandler(request: NextRequest, { params }: { params: Promise<{ ticker: string }> }) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const { ticker } = await params;
    const desde = request.nextUrl.searchParams.get('desde') ?? '';
    const hasta = request.nextUrl.searchParams.get('hasta') ?? '';
    return sectionResponse(() => getChartEvents(ticker, desde, hasta), EMPTY_EVENTS, timer);
}

export const GET = withAuthErrors(getHandler);
