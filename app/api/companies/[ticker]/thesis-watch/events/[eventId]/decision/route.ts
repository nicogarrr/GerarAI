import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

const DECISIONS = new Set(['mantener', 'actualizar', 'descartar']);

/**
 * BFF de la decisión sobre un suceso de la tesis viva: cierra el recorrido
 * aviso -> evidencia -> decisión. Sin este handler el POST del panel caía
 * en el catch-all [...rest] (404) y la decisión no se guardaba (A24).
 */
async function postHandler(request: Request, { params }: { params: Promise<{ ticker: string; eventId: string }> }) {
    await requireAuthenticatedUser();
    const { ticker, eventId } = await params;
    if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,32}$/.test(ticker) || !/^\d{1,18}$/.test(eventId)) {
        return Response.json({ status: 'unavailable' }, { status: 400 });
    }
    const payload = (await request.json().catch(() => null)) as { decision?: unknown } | null;
    if (!payload || typeof payload.decision !== 'string' || !DECISIONS.has(payload.decision)) {
        return Response.json({ status: 'unavailable' }, { status: 400 });
    }
    try {
        const data = await researchRequest<unknown>(
            `/api/companies/${encodeURIComponent(ticker)}/thesis-watch/events/${eventId}/decision`,
            {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ decision: payload.decision, actor: 'user' }),
            },
        );
        return Response.json(data, { headers: { 'Cache-Control': 'no-store' } });
    } catch {
        return Response.json({ status: 'unavailable' }, { status: 502, headers: { 'Cache-Control': 'no-store' } });
    }
}

export const POST = withAuthErrors(postHandler);
