import { NextResponse } from 'next/server';

/**
 * Sonda del backend FastAPI para la banda global de mantenimiento
 * (components/system/ServiceStatusBanner.tsx): GET /api/health del motor con
 * un timeout corto. No es la sonda de vida del frontend (app/api/health):
 * esa solo dice que Next responde, y el fallo que hay que detectar es el del
 * motor. Sin sesión y sin datos: solo revela si el backend responde o no.
 * `status: 'degraded'` del motor cuenta como caído: su base de datos no
 * responde y las lecturas de datos fallarían igual.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 3_000;

export async function GET() {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    const ok =
      res.ok &&
      typeof data === 'object' &&
      data !== null &&
      (data as { status?: unknown }).status === 'ok';
    return NextResponse.json(
      { status: ok ? 'ok' : 'down' },
      { headers: { 'Cache-Control': 'no-store' } },
    );
  } catch {
    return NextResponse.json(
      { status: 'down' },
      { headers: { 'Cache-Control': 'no-store' } },
    );
  }
}
