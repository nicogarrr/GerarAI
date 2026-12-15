import { randomUUID } from 'node:crypto';
import { NextResponse } from 'next/server';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const RELAY_TIMEOUT_MS = 15_000;

function localError(status: number, code: string, message: string, headers: Record<string, string> = {}) {
    // Solo para respuestas generadas aquí; las del motor conservan su propio ID.
    const requestId = randomUUID().replaceAll('-', '').slice(0, 16);
    return NextResponse.json(
        { error: { code, message, request_id: requestId } },
        { status, headers: { ...headers, 'Cache-Control': 'no-store', 'X-Request-Id': requestId } },
    );
}

function methodNotAllowed() {
    return localError(405, 'method_not_allowed', 'La API pública v1 es de solo lectura: usa GET.', {
        Allow: 'GET, HEAD',
    });
}

/**
 * Relay de la API pública v1 (GET /api/v1/*): reenvía la clave del usuario
 * (Bearer o X-API-Key) al backend, que la valida por hash con sus scopes y
 * su límite por clave/IP. Sin sesión: la autenticación ES la clave.
 * Se reenvía solo la última entrada de X-Forwarded-For (la añade Caddy),
 * mismo patrón que el feed ICS; el backend solo la acepta de peers en
 * forwarded_allow_ips, así el límite por IP es por cliente y no global.
 * Solo lectura: cualquier método que no sea GET/HEAD es 405 estándar.
 */
async function relay(request: Request, path: string[]) {
    // URL parsers normalize exact dot segments, even after encodeURIComponent.
    if (path.some((segment) => segment === '.' || segment === '..')) {
        return localError(400, 'invalid_path', 'La ruta de la API no es válida.');
    }
    const safePath = path.map((segment) => encodeURIComponent(segment)).join('/');
    const url = new URL(request.url);
    const headers: Record<string, string> = { Accept: 'application/json' };
    const authorization = request.headers.get('authorization');
    const apiKey = request.headers.get('x-api-key');
    if (authorization) headers.Authorization = authorization;
    if (apiKey) headers['X-API-Key'] = apiKey;
    const forwarded = (request.headers.get('x-forwarded-for') ?? '')
        .split(',')
        .pop()
        ?.trim();
    if (forwarded) headers['X-Forwarded-For'] = forwarded;
    try {
        const upstream = await fetch(
            `${BACKEND_URL}/api/v1/${safePath}${url.search}`,
            {
                method: 'GET',
                headers,
                cache: 'no-store',
                signal: AbortSignal.timeout(RELAY_TIMEOUT_MS),
            },
        );
        const text = await upstream.text();
        const responseHeaders: Record<string, string> = {
            'Content-Type': upstream.headers.get('content-type') ?? 'application/json',
            'Cache-Control': 'no-store',
        };
        for (const name of [
            'x-request-id',
            'x-ratelimit-limit',
            'x-ratelimit-remaining',
            'x-ratelimit-reset',
            'retry-after',
            'www-authenticate',
        ]) {
            const value = upstream.headers.get(name);
            if (value) responseHeaders[name] = value;
        }
        return new NextResponse(text, {
            status: upstream.status,
            headers: responseHeaders,
        });
    } catch {
        return localError(
            502, 'engine_unavailable', 'El motor de datos no responde. Reinténtalo en unos segundos.',
        );
    }
}

export async function GET(
    request: Request,
    { params }: { params: Promise<{ path: string[] }> },
) {
    const { path } = await params;
    return relay(request, path);
}

export const POST = methodNotAllowed;
export const PUT = methodNotAllowed;
export const PATCH = methodNotAllowed;
export const DELETE = methodNotAllowed;

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
