import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getAiAvailability, type AiAvailability, type AiFeature } from '@/lib/actions/ai-availability.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { NextRequest } from 'next/server';

// Conjunto cerrado: la feature nunca viaja libre hacia el backend.
const FEATURES: ReadonlySet<string> = new Set(['chat', 'thesis', 'analysis', 'debate']);

/** Disponibilidad de IA (chat/tesis/análisis/debate): GET propio para correr
 *  EN PARALELO con las demás lecturas de montaje de la ficha (las server
 *  actions de un cliente van en serie, medido en prod 7-dic-2026). */
async function getHandler(request: NextRequest) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const feature = request.nextUrl.searchParams.get('feature') ?? '';
    if (!FEATURES.has(feature)) {
        return Response.json(
            { data: null, error: 'invalid_feature' },
            { status: 400, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    return sectionResponse(() => getAiAvailability(feature as AiFeature), null as AiAvailability | null, timer);
}

export const GET = withAuthErrors(getHandler);
