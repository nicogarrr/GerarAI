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
    const search = (params.get('q') ?? '').trim();
    if (!/^\d+$/.test(raw) || !Number.isSafeInteger(Number(raw)) || !['true', 'false'].includes(priority)
        || search.length > 20) {
        return Response.json({ error: 'invalid-page' }, { status: 400, headers: { 'Cache-Control': 'no-store' } });
    }
    // Un 403 del motor acredita denegación de permiso. Un 401 del motor
    // también puede ser un fallo de firma y no acredita una sesión caducada;
    // el 401 local lo sigue produciendo withAuthErrors.
    return sectionResponse(() => getAlertInbox(Number(raw), priority === 'true', search), null, undefined, { preserveForbiddenStatus: true });
}

export const GET = withAuthErrors(getHandler);
