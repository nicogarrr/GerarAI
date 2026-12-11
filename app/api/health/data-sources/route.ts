import { NextResponse } from 'next/server';

/**
 * Salud agregada de las fuentes de datos (A13 H5): proxy de
 * GET /api/health/data-sources del backend FastAPI, mismo patrón que
 * /api/backend-status.
 *
 * El backend ya tiene este endpoint con un carril anónimo: sin token de
 * ops ni identidad firmada solo devuelve el estado agregado
 * (`overall_status`: healthy/degraded/unknown), sin vendors, latencias,
 * cuotas ni frenos 429. El detalle sigue exigiendo credenciales en el
 * backend y nunca se expone aquí: este proxy no reenvía ninguna cabecera
 * del cliente (tampoco `x-data-sources-token`), así que siempre cae en
 * el carril anónimo.
 *
 * Contrato:
 * - 200 `{overall_status: 'healthy' | 'degraded' | 'unknown'}`: estado
 *   agregado tal cual lo devuelve el backend.
 * - 503 `{overall_status: 'unknown'}`: el backend no responde.
 * - 502 `{overall_status: 'unknown'}`: el backend responde con HTTP de
 *   error o con algo ajeno al contrato.
 * Sin sesión: visibilidad pública de cuotas y frenos 429 a nivel agregado,
 * útil para diagnosticar 429/503 de proveedores sin exponer detalle.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 3_000;

function isAggregatedStatus(data: unknown): data is { overall_status: string } {
  return (
    typeof data === 'object' &&
    data !== null &&
    typeof (data as { overall_status?: unknown }).overall_status === 'string'
  );
}

export async function GET() {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health/data-sources`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    if (res.ok && isAggregatedStatus(data)) {
      return NextResponse.json(data, { headers: { 'Cache-Control': 'no-store' } });
    }
    return NextResponse.json(
      { overall_status: 'unknown' },
      { status: 502, headers: { 'Cache-Control': 'no-store' } },
    );
  } catch {
    return NextResponse.json(
      { overall_status: 'unknown' },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    );
  }
}
