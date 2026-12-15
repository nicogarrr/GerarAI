import { NextResponse } from 'next/server';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const RELAY_TIMEOUT_MS = 30_000;

/**
 * Relay del servidor MCP de solo lectura (POST /api/mcp): reenvía la clave
 * (Bearer o X-API-Key) y el cuerpo JSON-RPC al backend, que decide fail-closed
 * (404 sin flag, 503 sin token >=32, 401 clave inválida, 403 origen no
 * declarado, 429 límite). Sin sesión: la autenticación ES la clave.
 * Se reenvían Origin (la comprobación anti-rebinding es del backend) y solo
 * la última entrada de X-Forwarded-For (la añade Caddy), mismo patrón que
 * la API pública v1. Solo POST: no hay flujo SSE que enrutar.
 */
function methodNotAllowed() {
    return NextResponse.json(
        {
            jsonrpc: '2.0',
            id: null,
            error: { code: -32600, message: 'El servidor MCP solo acepta POST.' },
        },
        {
            status: 405,
            headers: { Allow: 'POST', 'Cache-Control': 'no-store' },
        },
    );
}

export async function POST(request: Request) {
    const headers: Record<string, string> = {
        Accept: 'application/json',
        'Content-Type': request.headers.get('content-type') ?? 'application/json',
    };
    const authorization = request.headers.get('authorization');
    const apiKey = request.headers.get('x-api-key');
    const origin = request.headers.get('origin');
    if (authorization) headers.Authorization = authorization;
    if (apiKey) headers['X-API-Key'] = apiKey;
    if (origin) headers.Origin = origin;
    const forwarded = (request.headers.get('x-forwarded-for') ?? '')
        .split(',')
        .pop()
        ?.trim();
    if (forwarded) headers['X-Forwarded-For'] = forwarded;
    try {
        const body = await request.text();
        const upstream = await fetch(`${BACKEND_URL}/api/mcp`, {
            method: 'POST',
            headers,
            body,
            cache: 'no-store',
            signal: AbortSignal.timeout(RELAY_TIMEOUT_MS),
        });
        const text = await upstream.text();
        const responseHeaders: Record<string, string> = {
            'Content-Type': upstream.headers.get('content-type') ?? 'application/json',
            'Cache-Control': 'no-store',
        };
        for (const name of ['retry-after', 'www-authenticate']) {
            const value = upstream.headers.get(name);
            if (value) responseHeaders[name] = value;
        }
        return new NextResponse(text || null, {
            status: upstream.status,
            headers: responseHeaders,
        });
    } catch {
        return NextResponse.json(
            {
                jsonrpc: '2.0',
                id: null,
                error: {
                    code: -32603,
                    message: 'El motor de datos no responde. Reinténtalo en unos segundos.',
                },
            },
            { status: 502, headers: { 'Cache-Control': 'no-store' } },
        );
    }
}

export const GET = methodNotAllowed;
export const PUT = methodNotAllowed;
export const PATCH = methodNotAllowed;
export const DELETE = methodNotAllowed;

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
