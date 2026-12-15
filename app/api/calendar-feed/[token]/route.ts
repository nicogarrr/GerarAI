import { NextRequest, NextResponse } from 'next/server';

import { LOCALE_COOKIE, parseLocale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const BACKEND_URL = process.env.FMP_BACKEND_URL;

// Mismo formato exacto que emite el backend (calendar_feed_service):
// "gfc_" + 43 caracteres urlsafe de secrets.token_urlsafe(32).
// Un token con otro formato recibe el mismo 404 que uno revocado (no se distingue).
const TOKEN_RE = /^gfc_[A-Za-z0-9_-]{43}\.ics$/;

/**
 * Proxy PÚBLICO del feed ICS de resultados. Las apps de calendario (Apple,
 * Google, Outlook) lo descargan directamente, sin sesión: el token de la URL
 * es la credencial. Reenvía tal cual la respuesta del backend
 * (/api/calendar/feed/<token>.ics), incluido su 404 uniforme.
 */
export async function GET(
    request: NextRequest,
    { params }: { params: Promise<{ token: string }> },
) {
    const localeCookie = request.headers.get('cookie')?.match(new RegExp(`(?:^|;\\s*)${LOCALE_COOKIE}=([^;]+)`))?.[1];
    const t = createTranslator(parseLocale(localeCookie ? decodeURIComponent(localeCookie) : undefined));
    const { token } = await params;
    if (!TOKEN_RE.test(token)) {
        return new NextResponse('No encontrado', { status: 404 });
    }
    if (!BACKEND_URL) {
        return NextResponse.json({ error: 'Servicio no disponible ahora mismo' }, { status: 503 });
    }
    // La IP real la ve este proxy, no el backend: sin reenviarla, el límite
    // por IP del backend (enforce_public_ip_rate_limit, 60/min) agrupa TODO
    // el tráfico del feed en la IP del contenedor frontend — un solo cliente
    // puede agotar el cubo y dejar sin feed a todos. Se reenvía solo la
    // última entrada de X-Forwarded-For (la añade el proxy más cercano,
    // Caddy), mismo patrón que app/api/client-errors; el backend solo la
    // acepta de peers en forwarded_allow_ips.
    const forwarded = (request.headers.get('x-forwarded-for') ?? '').split(',').pop()?.trim();
    let upstream: Response;
    try {
        upstream = await fetch(`${BACKEND_URL}/api/calendar/feed/${token}`, {
            cache: 'no-store',
            // A16 rendimiento: sin plazo, un backend colgado retenia la
            // peticion del cliente de calendario sin limite (y su reintento
            // apilaba otra). 15 s = presupuesto global de researchRequest.
            signal: AbortSignal.timeout(15_000),
            ...(forwarded ? { headers: { 'X-Forwarded-For': forwarded } } : {}),
        });
    } catch {
        return NextResponse.json({ error: t('errors.relay.backendUnavailable') }, { status: 503 });
    }
    if (!upstream.ok) {
        // Solo el 404 del backend (token desconocido o revocado) se traduce a
        // 404; un 5xx/401 del backend o un fallo de red son un 502/503, nunca
        // un 404 que haría parecer revocado un feed sano.
        return upstream.status === 404
            ? new NextResponse('No encontrado', { status: 404 })
            : NextResponse.json({ error: t('errors.relay.backendUnavailable') }, { status: 502 });
    }
    // El plazo también cubre la lectura del cuerpo: si vence a mitad del
    // ICS, text() rechaza y debe salir el mismo 503 honesto, no un 500.
    let body: string;
    try {
        body = await upstream.text();
    } catch {
        return NextResponse.json({ error: t('errors.relay.backendUnavailable') }, { status: 503 });
    }
    return new NextResponse(body, {
        status: 200,
        headers: {
            'Content-Type': 'text/calendar; charset=utf-8',
            // El feed solo cambia con el refresco de fechas; nada de caché
            // agresiva para que una fecha corregida se vea pronto.
            'Cache-Control': 'no-cache',
            // URL con credencial implícita: fuera de buscadores y sin referrer.
            'X-Robots-Tag': 'noindex',
            'Referrer-Policy': 'no-referrer',
        },
    });
}
