import { NextResponse } from 'next/server';

/**
 * Relé público de errores del navegador hacia POST /api/client-errors del
 * backend (que ya es público a propósito: sendBeacon no puede llevar firma).
 * Sin sesión, cookies ni cabeceras del cliente: solo reenvía el cuerpo JSON
 * (tope 8 KB, el mismo del backend) y devuelve el estado sin cuerpo.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const MAX_BODY_BYTES = 8 * 1024;
const FORWARD_TIMEOUT_MS = 3000;

function empty(status: number, headers?: Record<string, string>) {
    return new NextResponse(null, { status, headers: { 'Cache-Control': 'no-store', ...headers } });
}

export async function POST(request: Request) {
    const declared = Number(request.headers.get('content-length') ?? '0');
    if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) return empty(413);
    const body = await request.text();
    if (new TextEncoder().encode(body).length > MAX_BODY_BYTES) return empty(413);
    // La IP real la ve el relé, no el backend: se reenvía solo la última entrada
    // de X-Forwarded-For (la añade el proxy más cercano) para el límite por IP.
    const forwarded = (request.headers.get('x-forwarded-for') ?? '').split(',').pop()?.trim();
    try {
        const response = await fetch(`${process.env.FMP_BACKEND_URL ?? 'http://localhost:8000'}/api/client-errors`, {
            method: 'POST',
            body,
            headers: { 'Content-Type': 'application/json', ...(forwarded ? { 'X-Forwarded-For': forwarded } : {}) },
            cache: 'no-store',
            signal: AbortSignal.timeout(FORWARD_TIMEOUT_MS),
        });
        const retry = response.headers.get('retry-after');
        return empty(response.status, retry ? { 'Retry-After': retry } : undefined);
    } catch {
        return empty(502);
    }
}
