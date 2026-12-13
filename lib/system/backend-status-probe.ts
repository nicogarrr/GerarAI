import { cachedPublicProbe, type PublicProbeResult } from '@/lib/system/public-probe-cache';

/**
 * Sonda del backend FastAPI compartida por /api/backend-status (banda
 * global de mantenimiento y monitores externos) y por la página pública
 * /estado, que la espera en el servidor para pintar el estado real en el
 * HTML inicial en vez de «Comprobando…» hasta que el cliente monta y
 * hace su propio fetch (r33: uso real sin sesión, 2026-12-13; el texto
 * SSR de /estado era solo «Comprobando…» con el motor sano).
 *
 * Contrato (sin sesión y sin datos: solo si el backend responde o no):
 * - `ok`: el motor responde y su /api/health dice `ok`.
 * - `degraded`: el motor responde pero su /api/health no dice `ok`
 *   (`reason`: `database` si el SELECT 1 falla, `schema` si hay problemas
 *   de migración a medio aplicar, `degraded` en otro caso).
 * - `down`: el motor no responde o su /api/health devuelve HTTP de error
 *   (`reason`: `unreachable`, HTTP 503 para que un monitor externo
 *   estándar alerte por código).
 * Además propaga la `version` que ya devuelve el /api/health del backend
 * (`main-<sha>`, con lista blanca) para confirmar desde fuera qué
 * despliegue está vivo, y el techo por consulta efectivo si es plausible.
 *
 * Coalescing + caché de 5 s (A14, lib/system/public-probe-cache): la
 * página y la ruta comparten la misma entrada `backend-status`, así que
 * pintar /estado en servidor no añade sondas contra el backend.
 */

export type BackendStatus = 'ok' | 'degraded' | 'down';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 3_000;

type BackendHealth = {
  status?: unknown;
  database?: unknown;
  schema?: unknown;
  version?: unknown;
  statement_timeout_ms?: unknown;
};

// Techo por consulta efectivo del backend (A15, #8034): se propaga solo si
// es un entero en un rango plausible. Permite verificar desde fuera, tras
// cada deploy, que el statement_timeout de 60 s sigue activo y un override
// del .env no lo ha dejado a 0 en silencio.
function statementTimeoutOf(data: BackendHealth): number | undefined {
  const value = data.statement_timeout_ms;
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 600_000
    ? value
    : undefined;
}

// Lista blanca de versión (A14), mismo criterio que readiness/data-sources:
// solo se propaga en público el formato que el deploy realmente produce
// (`main-<sha corto>`, o `main-unknown` sin git). Cualquier otra cadena del
// backend (una URL interna, un detalle de error) no sale por esta sonda.
const VERSION_PATTERN = /^main-([0-9a-f]{7,40}|unknown)$/;

function versionOf(data: BackendHealth): string | undefined {
  return typeof data.version === 'string' && VERSION_PATTERN.test(data.version)
    ? data.version
    : undefined;
}

function degradedReason(data: BackendHealth): string {
  if (data.database !== 'ok') return 'database';
  if (Array.isArray(data.schema) && data.schema.length > 0) return 'schema';
  return 'degraded';
}

async function probeBackend(): Promise<PublicProbeResult> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    const backend: BackendHealth =
      typeof data === 'object' && data !== null ? (data as BackendHealth) : {};
    const version = versionOf(backend);
    const statementTimeoutMs = statementTimeoutOf(backend);
    const ceiling = statementTimeoutMs === undefined ? {} : { statement_timeout_ms: statementTimeoutMs };
    if (res.ok && backend.status === 'ok') {
      return { status: 200, body: { status: 'ok', ...(version ? { version } : {}), ...ceiling } };
    }
    if (res.ok) {
      return {
        status: 200,
        body: {
          status: 'degraded',
          ...(version ? { version } : {}),
          ...ceiling,
          reason: degradedReason(backend),
        },
      };
    }
    // `down` es 503, no 200 (A14): un monitor externo estándar alerta por
    // código HTTP; con 200 la caída del motor era invisible para él (la
    // banda sí lo veía porque parsea el cuerpo y exige res.ok + status ok).
    // `degraded` se queda en 200, como readiness con presión de pool. El
    // 503 también se cachea 5 s (#8049): no enmascara la caída, la repite.
    return {
      status: 503,
      body: { status: 'down', ...(version ? { version } : {}), reason: 'unreachable' },
    };
  } catch {
    return { status: 503, body: { status: 'down', reason: 'unreachable' } };
  }
}

/** Resultado completo de la sonda (cuerpo público + código HTTP). */
export function getBackendStatusProbe(): Promise<PublicProbeResult> {
  return cachedPublicProbe('backend-status', probeBackend);
}

/**
 * Solo el estado en lenguaje llano, para pintar en servidor (/estado).
 * La sonda nunca rechaza: un backend caído es `down`, no una excepción
 * que tumbe la página que precisamente informa de la caída.
 */
export async function getBackendStatus(): Promise<BackendStatus> {
  const { body } = await getBackendStatusProbe();
  return body.status === 'ok' || body.status === 'degraded' ? body.status : 'down';
}
