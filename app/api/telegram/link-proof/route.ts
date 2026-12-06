import { NextRequest, NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const RELAY_TIMEOUT_MS = 10_000;

/**
 * Relay público de vinculación Telegram. Asistenta (servidor del bot) firma
 * el cuerpo exacto con HMAC y el secreto compartido; el backend lo verifica
 * en /api/telegram/link-proof. Este proxy se limita a reenviar cuerpo y
 * cabeceras de firma sin tocarlos: cualquier cambio invalidaría la firma.
 * No lleva sesión: la autenticación ES la firma HMAC.
 */
export async function POST(request: NextRequest) {
    const body = await request.text();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const timestamp = request.headers.get('x-asistenta-timestamp');
    const signature = request.headers.get('x-asistenta-signature');
    if (timestamp) headers['X-Asistenta-Timestamp'] = timestamp;
    if (signature) headers['X-Asistenta-Signature'] = signature;
    try {
        const upstream = await fetch(`${BACKEND_URL}/api/telegram/link-proof`, {
            method: 'POST',
            headers,
            body,
            cache: 'no-store',
            signal: AbortSignal.timeout(RELAY_TIMEOUT_MS),
        });
        const text = await upstream.text();
        return new NextResponse(text, {
            status: upstream.status,
            headers: {
                'Content-Type': upstream.headers.get('content-type') ?? 'application/json',
                'Cache-Control': 'no-store',
            },
        });
    } catch {
        return NextResponse.json(
            { error: 'Motor no disponible.' },
            { status: 502, headers: { 'Cache-Control': 'no-store' } },
        );
    }
}
