import { getAlertInbox } from '@/lib/actions/alerts.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { withAuthErrors } from '@/lib/auth/route-auth';
import { sectionResponse } from '@/lib/home/section-response';

/** Solo la bandeja al paginar o actuar: no repetir reglas ni canales. */
async function getHandler(request: Request) {
    await requireAuthenticatedUser();
    const params = new URL(request.url).searchParams;
    const raw = params.get('offset') ?? '0';
    const priority = params.get('priority_only') ?? 'true';
    if (!/^\d+$/.test(raw) || !Number.isSafeInteger(Number(raw)) || !['true', 'false'].includes(priority)) {
        return Response.json({ error: 'invalid-page' }, { status: 400, headers: { 'Cache-Control': 'no-store' } });
    }
    return sectionResponse(() => getAlertInbox(Number(raw), priority === 'true'), null);
}

export const GET = withAuthErrors(getHandler);
