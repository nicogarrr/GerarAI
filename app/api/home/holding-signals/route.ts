import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getHoldingSignals } from '@/lib/actions/holding-signals.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { HoldingSignalsWithFailures } from '@/lib/portfolio/holding-signals';
import type { NextRequest } from 'next/server';

// Mismo tope que la action: la URL es pública al cliente y no debe amplificar
// una petición con cientos de símbolos.
const MAX_SYMBOLS = 60;
const FALLBACK: HoldingSignalsWithFailures = { fairValues: {}, fairValueAbsences: {}, fairValuesFailed: true, dca: null, dcaAbsences: {}, dcaFailed: true };

/** Señales de posiciones del inicio (valor justo + nivel DCA): GET propio
 *  para correr EN PARALELO con las demás secciones (las server actions de un
 *  cliente van en serie, medido en prod 7-dic-2026). Auth antes de leer
 *  parámetros; mismo vacío honesto que la action original. */
async function getHandler(request: NextRequest) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const symbols = Array.from(new Set(
        (request.nextUrl.searchParams.get('symbols') ?? '')
            .split(',')
            .map((s) => s.trim().toUpperCase())
            .filter(Boolean),
    )).slice(0, MAX_SYMBOLS);
    return sectionResponse(() => getHoldingSignals(symbols), FALLBACK, timer);
}

export const GET = withAuthErrors(getHandler);
