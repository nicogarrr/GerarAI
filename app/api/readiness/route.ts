import { NextResponse } from 'next/server';
import { cachedPublicProbe, type PublicProbeResult } from '@/lib/system/public-probe-cache';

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
 *   object_storage, pool, queues, embeddings, scheduler, llm}}`: motor listo.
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
 * El cuerpo NO se reenvía tal cual: se reconstruye con lista blanca
 * (status ready/degraded + los nueve checks conocidos con valores
 * `ok`/`error:<código>` y dos estados explícitos de cuota solo para `llm`),
 * así un campo nuevo del backend nunca se
 * expone en público por accidente (auditoría ronda 3).
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 5_000;

type ReadinessBody = {
  status?: unknown;
  checks?: unknown;
};

const CHECK_KEYS = ['database', 'redis', 'qdrant', 'object_storage', 'pool', 'queues', 'embeddings', 'scheduler', 'llm'] as const;
const CHECK_VALUE = /^(ok|error:[A-Za-z0-9_]+)$/;

function sanitizeReadiness(
  data: unknown,
): { status: string; checks: Record<string, string> } | null {
  if (typeof data !== 'object' || data === null) return null;
  const body = data as ReadinessBody;
  if (body.status !== 'ready' && body.status !== 'degraded') return null;
  if (typeof body.checks !== 'object' || body.checks === null) return null;
  const raw = body.checks as Record<string, unknown>;
  const checks: Record<string, string> = {};
  for (const key of CHECK_KEYS) {
    const value = raw[key];
    if (typeof value === 'string') {
      const llmQuota = key === 'llm' && (value === 'degraded:quota' || value === 'degraded:quota_unverified');
      checks[key] = CHECK_VALUE.test(value) || llmQuota ? value : 'error:unknown';
    }
  }
  // Defensa en profundidad (A15): el agregado se recalcula aquí, no se
  // cree a ciegas. Si algún check conocido no está ok —o falta, que es
  // otra forma de no estar ok— el estado público nunca dice `ready`,
  // aunque el backend lo afirmase (regresión tipo A14: ready con
  // object_storage caído, medido en producción el 12-dic-2026 antes del
  // arreglo en el backend). El código HTTP no cambia: lo decide el
  // backend (503 solo con BD/LLM caídos).
  const allOk = CHECK_KEYS.every((key) => checks[key] === 'ok');
  return { status: allOk ? body.status : 'degraded', checks };
}

async function probeBackend(): Promise<PublicProbeResult> {
  try {
    const res = await fetch(`${BACKEND_URL}/health/ready`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    const sanitized = sanitizeReadiness(data);
    if (sanitized) return { status: res.status, body: sanitized };
    return { status: 502, body: { status: 'unavailable', checks: {} } };
  } catch {
    return { status: 503, body: { status: 'unavailable', checks: {} } };
  }
}

export async function GET() {
  // Coalescing + caché de 5 s (A14): la sonda anónima no puede
  // amplificarse contra el backend (ver lib/system/public-probe-cache).
  const result = await cachedPublicProbe('readiness', probeBackend);
  return NextResponse.json(result.body, {
    status: result.status,
    headers: { 'Cache-Control': 'no-store' },
  });
}
