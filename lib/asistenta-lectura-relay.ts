import { NextResponse } from 'next/server';

import { DEFAULT_LOCALE } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const RELAY_TIMEOUT_MS = 10_000;

/**
 * Relay público de lectura de Asistenta (GET /api/asistenta/*), hermano del
 * de vinculación Telegram: reenvía ruta y cabeceras de firma sin tocarlas
 * (la firma v2 ata método y ruta; cualquier cambio la invalidaría). No
 * lleva sesión: la autenticación ES la firma HMAC, y el backend la verifica
 * tras su flag ASISTENTA_LECTURA_ENABLED (apagado por defecto: 404).
 */
export async function relayAsistentaLectura(request: Request, path: string) {
    const headers: Record<string, string> = { Accept: 'application/json' };
    const timestamp = request.headers.get('x-asistenta-timestamp');
    const signature = request.headers.get('x-asistenta-signature');
    if (timestamp) headers['X-Asistenta-Timestamp'] = timestamp;
    if (signature) headers['X-Asistenta-Signature'] = signature;
    try {
        const upstream = await fetch(`${BACKEND_URL}${path}`, {
            method: 'GET',
            headers,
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
