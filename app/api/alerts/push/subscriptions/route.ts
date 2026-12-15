import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { registerPushDevice, removePushDevice } from '@/lib/actions/push.actions';

/**
 * Alta/baja del dispositivo push por HTTP propio, para el service worker:
 * cuando el navegador rota la suscripción (`pushsubscriptionchange`) no hay
 * página abierta que ejecute la server action, así que el SW re-registra la
 * nueva suscripción aquí con la cookie de sesión. Misma validación que la
 * acción (el backend además exige https y un servicio de push conocido,
 * anti-SSRF); sin sesión, 401 y el dispositivo se repara al abrir /alerts.
 */

function cleanString(value: unknown, max: number): string | null {
    return typeof value === 'string' && value.length > 0 && value.length <= max ? value : null;
}

async function postHandler(request: Request) {
    await requireAuthenticatedUser();
    const body = (await request.json().catch(() => null)) as {
        endpoint?: unknown;
        keys?: { p256dh?: unknown; auth?: unknown };
        user_agent?: unknown;
        remove_endpoint?: unknown;
    } | null;
    const endpoint = cleanString(body?.endpoint, 2048);
    const p256dh = cleanString(body?.keys?.p256dh, 512);
    const auth = cleanString(body?.keys?.auth, 512);
    if (!endpoint || !p256dh || !auth) {
        return Response.json(
            { error: 'Suscripción push no válida' },
            { status: 400, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    await registerPushDevice({
        endpoint,
        keys: { p256dh, auth },
        user_agent: cleanString(body?.user_agent, 200) ?? undefined,
    });
    // Rotación: la suscripción vieja deja de existir en el navegador; si no
    // se olvida, el panel contaría un dispositivo fantasma y cada envío
    // pagaría un 410. Best-effort: el alta nueva ya está guardada.
    const removeEndpoint = cleanString(body?.remove_endpoint, 2048);
    if (removeEndpoint && removeEndpoint !== endpoint) {
        await removePushDevice(removeEndpoint).catch(() => undefined);
    }
    return Response.json({ ok: true }, { headers: { 'Cache-Control': 'no-store' } });
}

export const POST = withAuthErrors(postHandler);
