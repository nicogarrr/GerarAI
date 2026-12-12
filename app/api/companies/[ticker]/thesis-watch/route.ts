import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

/**
 * BFF de la tesis viva (hitos + línea temporal): ThesisWatchPanel pide
 * /api/companies/<ticker>/thesis-watch al navegador; sin este handler el
 * catch-all [...rest] devolvía 404 y el panel no pintaba nunca en prod
 * (guard raw-fetch-api-contract, A24). El backend ya expone la ruta.
 */
async function getHandler(_request: Request, { params }: { params: Promise<{ ticker: string }> }) {
    await requireAuthenticatedUser();
    const { ticker } = await params;
    if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,32}$/.test(ticker)) {
        return Response.json({ status: 'unavailable' }, { status: 400 });
    }
    try {
        const data = await researchRequest<unknown>(
            `/api/companies/${encodeURIComponent(ticker)}/thesis-watch`,
        );
        return Response.json(data, { headers: { 'Cache-Control': 'no-store' } });
    } catch {
        return Response.json({ status: 'unavailable' }, { status: 502, headers: { 'Cache-Control': 'no-store' } });
    }
}

export const GET = withAuthErrors(getHandler);
