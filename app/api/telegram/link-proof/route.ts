import { NextResponse } from 'next/server';

import { DEFAULT_LOCALE } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const MAX_BODY_BYTES = 8 * 1024;
const RELAY_TIMEOUT_MS = 10_000;

/**
 * Relay público de vinculación Telegram. Asistenta (servidor del bot) firma
 * el cuerpo exacto con HMAC y el secreto compartido; el backend lo verifica
 * en /api/telegram/link-proof. Este proxy se limita a reenviar cuerpo y
 * cabeceras de firma sin tocarlos: cualquier cambio invalidaría la firma.
 * No lleva sesión: la autenticación ES la firma HMAC. Tope de 8 KB como el
 * relé hermano de client-errors (los tokens de vinculación caben de sobra).
 */
function tooLarge() {
    return NextResponse.json(
        { error: createTranslator(DEFAULT_LOCALE)('errors.relay.bodyTooLarge') },
        { status: 413, headers: { 'Cache-Control': 'no-store' } },
    );
}

export async function POST(request: Request) {
    const declared = Number(request.headers.get('content-length') ?? '0');
    if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) return tooLarge();
    const body = await request.text();
    if (new TextEncoder().encode(body).length > MAX_BODY_BYTES) return tooLarge();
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
            { error: createTranslator(DEFAULT_LOCALE)('errors.relay.engineUnavailable') },
            { status: 502, headers: { 'Cache-Control': 'no-store' } },
        );
    }
}
