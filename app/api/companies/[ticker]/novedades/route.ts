import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

async function getHandler(request: Request, { params }: { params: Promise<{ ticker: string }> }) {
    await requireAuthenticatedUser();
    const { ticker } = await params;
    if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,32}$/.test(ticker)) return Response.json({ status: 'unavailable' }, { status: 400 });
    const days = new URL(request.url).searchParams.get('days') ?? '14';
    // Solo un entero 1-30: nada de texto libre hacia el backend.
    if (!/^\d{1,2}$/.test(days) || Number(days) < 1 || Number(days) > 30) {
        return Response.json({ status: 'unavailable' }, { status: 400 });
    }
    try {
        const data = await researchRequest<unknown>(
            `/api/companies/${encodeURIComponent(ticker)}/novedades?days=${days}`,
        );
        return Response.json(data, { headers: { 'Cache-Control': 'no-store' } });
    } catch {
        return Response.json({ status: 'unavailable' }, { status: 502, headers: { 'Cache-Control': 'no-store' } });
    }
}

export const GET = withAuthErrors(getHandler);
