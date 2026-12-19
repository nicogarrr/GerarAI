import { NextResponse } from 'next/server';
import { cachedPublicProbe, type PublicProbeResult } from '@/lib/system/public-probe-cache';
import { authRuntimeCheck } from '@/lib/system/auth-status';
import { APP_BUILD_SHA_SHORT } from '@/lib/config/brand';
import { BACKEND_PROBE_TIMEOUT_MS } from '@/lib/system/status-probe-reading';
import { classifyStatusImpact, type StatusImpact } from '@/lib/system/status-impact';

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
 *   object_storage, pool, queues, embeddings, scheduler, llm, schema,
 *   auth, version}}`: motor listo Y puerta de entrada viva. `auth` es la
 *   sonda runtime de sign-in (configuración + handler de Better Auth en
 *   /api/auth/ok, sin credenciales) y `version` exige que frontend y
 *   backend sirvan el mismo build; `schema` es Alembic en head.
 * - 503 con `checks.auth` en error: el motor puede estar sano pero nadie
 *   puede iniciar sesión (15-dic-2026: readiness verde con el login caído
 *   por «trustedSiteOrigins is not defined»). La puerta caída es
 *   hard-required para el monitor, igual que BD/LLM en el backend; esta
 *   ruta no es el healthcheck Docker de ningún contenedor.
 * - 200 `{status: 'degraded', checks}`: motor responde pero con presión
 *   de pool o una dependencia opcional caída (por diseño del backend, la
 *   presión de pool no tira 503: es transitoria y el healthcheck Docker
 *   depende de este endpoint).
 * - 503 con el mismo cuerpo: BD o LLM caídos (únicas dependencias
 *   hard-required del backend).
 * - 503 `{status: 'unavailable', checks: {}}`: el backend no responde.
 * - 502 `{status: 'unavailable', checks: {}}`: el backend responde con
 *   algo que no es el contrato de readiness.
 * `impact` (none | provider | service | outage) separa la limitación
 * de proveedor externo —solo la cuota de IA declarada, con el resto
 * operativo— de la degradación del propio servicio y de la caída, sin
 * cambiar ni `status` ni el código HTTP que mira el monitor.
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
// Mismo presupuesto que /api/backend-status: dos relojes sobre el mismo
// /health/ready producían ready aquí y down allí (2026-12-18).
const PROBE_TIMEOUT_MS = BACKEND_PROBE_TIMEOUT_MS;

type ReadinessBody = {
  status?: unknown;
  checks?: unknown;
  version?: unknown;
};

const BACKEND_VERSION = /^main-([0-9a-f]{7,40})$/;

/**
 * Frontend y backend en el mismo build: sin esto, un swap a medias
 * (frontend nuevo contra backend viejo o al revés) salía «ready» y los
 * fallos de contrato se veían como bugs de usuario. Sin SHA horneado en
 * el frontend o sin versión del backend no hay evidencia: error:unknown
 * degrada, nunca se afirma ready por omisión (A15).
 */
function versionCheck(backendVersion: unknown): string {
  const match = typeof backendVersion === 'string' ? BACKEND_VERSION.exec(backendVersion) : null;
  if (!match || !APP_BUILD_SHA_SHORT) return 'error:unknown';
  return match[1].startsWith(APP_BUILD_SHA_SHORT) || APP_BUILD_SHA_SHORT.startsWith(match[1])
    ? 'ok'
    : 'error:mismatch';
}

const CHECK_KEYS = ['database', 'redis', 'qdrant', 'object_storage', 'pool', 'queues', 'embeddings', 'scheduler', 'llm', 'schema'] as const;
const CHECK_VALUE = /^(ok|error:[A-Za-z0-9_]+)$/;

function sanitizeReadiness(
  data: unknown,
  auth: string,
): { status: string; impact: StatusImpact; checks: Record<string, string> } | null {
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
  checks.auth = auth;
  checks.version = versionCheck(body.version);
  const allOk = CHECK_KEYS.every((key) => checks[key] === 'ok')
    && checks.auth === 'ok' && checks.version === 'ok';
  const status = allOk ? body.status : 'degraded';
  const nonOk = [...CHECK_KEYS, 'auth', 'version'].filter((key) => checks[key] !== 'ok');
  const impact = classifyStatusImpact({
    status: status === 'ready' ? 'ok' : 'degraded',
    nonOkComponents: nonOk,
    // Solo la cuota de IA declarada es limitación de proveedor; un
    // error de configuración de la IA es degradación del servicio.
    providerLimitedComponents:
      checks.llm === 'degraded:quota' || checks.llm === 'degraded:quota_unverified'
        ? ['llm']
        : [],
  });
  return { status, impact, checks };
}

async function probeBackend(): Promise<PublicProbeResult> {
  // La puerta se sondea en paralelo con el motor: si el backend no
  // responde, el cuerpo sigue diciendo si el sign-in vive o no.
  const authPromise = authRuntimeCheck().catch(() => 'error:runtime' as const);
  try {
    const res = await fetch(`${BACKEND_URL}/health/ready`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    const auth = await authPromise;
    const sanitized = sanitizeReadiness(data, auth);
    if (sanitized) {
      // Sign-in caído = 503 aunque el motor responda 200: el monitor que
      // solo mira el código HTTP tiene que enterarse de que la puerta
      // está cerrada. El resto de degradados conserva el código del
      // backend (presión de pool y opcionales no tumban el código).
      const status = auth !== 'ok' && res.status === 200 ? 503 : res.status;
      return { status, body: sanitized };
    }
    return { status: 502, body: { status: 'unavailable', impact: 'outage', checks: { auth } } };
  } catch {
    const auth = await authPromise;
    return { status: 503, body: { status: 'unavailable', impact: 'outage', checks: { auth } } };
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
