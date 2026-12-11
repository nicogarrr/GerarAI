import { NextResponse } from 'next/server';

/**
 * Readiness pública del motor (A13 H1): proxy de GET /health/ready del
 * backend FastAPI, mismo patrón que /api/backend-status.
 *
 * El /health/ready del backend mide la presión del pool de BD (#7956, la
 * lección directa de A11) y sondea BD, Redis, Qdrant, object storage y LLM
 * en paralelo, pero era inalcanzable desde fuera: el middleware de Next
 * redirige /health/* a /sign-in (307) y Caddy solo proxea al frontend.
 * Esta ruta vive bajo /api/*, que el session-gate deja pública (cada
 * handler se autentica solo), así que cualquier monitor externo puede
 * leerla sin sesión.
 *
 * Contrato (tal cual lo devuelve el backend):
 * - 200 `{status: 'ready', checks: {database, redis, qdrant,
 *   object_storage, pool, llm}}`: motor listo.
 * - 200 `{status: 'degraded', checks}`: motor responde pero con presión
 *   de pool o una dependencia opcional caída (por diseño del backend, la
 *   presión de pool no tira 503: es transitoria y el healthcheck Docker
 *   depende de este endpoint).
 * - 503 con el mismo cuerpo: BD o LLM caídos (únicas dependencias
 *   hard-required del backend).
 * - 503 `{status: 'unavailable', checks: {}}`: el backend no responde.
 * - 502 `{status: 'unavailable', checks: {}}`: el backend responde con
 *   algo que no es el contrato de readiness.
 * Sin sesión y sin datos: solo salud del motor, nunca cifras ni contenido.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 5_000;

type ReadinessBody = {
  status?: unknown;
  checks?: unknown;
};

function isReadinessBody(data: unknown): data is { status: string; checks: Record<string, string> } {
  return (
    typeof data === 'object' &&
    data !== null &&
    typeof (data as ReadinessBody).status === 'string' &&
    typeof (data as ReadinessBody).checks === 'object' &&
    (data as ReadinessBody).checks !== null
  );
}

export async function GET() {
  try {
    const res = await fetch(`${BACKEND_URL}/health/ready`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    if (isReadinessBody(data)) {
      return NextResponse.json(data, {
        status: res.status,
        headers: { 'Cache-Control': 'no-store' },
      });
    }
    return NextResponse.json(
      { status: 'unavailable', checks: {} },
      { status: 502, headers: { 'Cache-Control': 'no-store' } },
    );
  } catch {
    return NextResponse.json(
      { status: 'unavailable', checks: {} },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    );
  }
}
