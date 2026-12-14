import { getBackendStatusHistory, recordBackendStatus, type BackendStatusHistorySnapshot } from '@/lib/system/backend-status-history';
import { cachedPublicProbe, type PublicProbeResult } from '@/lib/system/public-probe-cache';

/**
 * Sonda del servicio compartida por /api/backend-status (banda global de
 * mantenimiento y monitores externos) y por la página pública /estado,
 * que la espera en el servidor para pintar el estado real en el HTML
 * inicial en vez de «Comprobando…» hasta que el cliente monta y hace su
 * propio fetch (r33).
 *
 * Estado POR COMPONENTE, sin fingir (2026-12-14): antes /estado solo
 * miraba el /api/health del backend (SELECT 1 + esquema) y decía
 * «Operativo» mientras el backend devolvía 502 en las rutas reales por
 * una dependencia caída que health no sondea. Ahora la sonda cruza dos
 * fuentes del motor en paralelo:
 * - GET /api/health: ¿responde el motor? ¿BD y esquema sanos? ¿versión?
 * - GET /health/ready: database, redis, qdrant, object_storage, pool,
 *   queues, embeddings y llm, uno a uno.
 * El agregado nunca dice `ok` si algún componente conocido no está ok,
 * si falta, o si readiness no se pudo leer: en ese caso es `degraded`
 * (o `down` si el motor no responde, devuelve HTTP de error, o
 * readiness declara caída una dependencia dura con 503).
 *
 * Contrato público (sin sesión y sin datos internos: solo estados):
 * - `status`: ok | degraded | down (down = HTTP 503 para monitores).
 * - `components`: web, engine, database, schema, scheduler, redis, search, storage, pool,
 *   queues, embeddings, llm -> ok | degraded | down | unknown.
 *   `unknown` es honesto: si el motor no responde no se afirma que
 *   Redis esté caído ni que esté sano, no se sabe.
 * - `version` (`main-<sha>`, lista blanca) y `reason` cuando no es ok.
 * - `statement_timeout_ms` efectivo si es plausible (ver A15 abajo).
 *
 * Coalescing + caché de 5 s (A14, lib/system/public-probe-cache): la
 * página y la ruta comparten la misma entrada `backend-status`, así que
 * pintar /estado en servidor no añade sondas contra el backend.
 */

export type BackendStatus = 'ok' | 'degraded' | 'down';
export type ComponentStatus = 'ok' | 'degraded' | 'down' | 'unknown';

export const SERVICE_COMPONENTS = [
  'web',
  'engine',
  'database',
  'schema',
  'scheduler',
  'redis',
  'search',
  'storage',
  'pool',
  'queues',
  'embeddings',
  'llm',
] as const;
export type ServiceComponent = (typeof SERVICE_COMPONENTS)[number];
export type ServiceComponents = Record<ServiceComponent, ComponentStatus>;

export type ServiceStatus = {
  status: BackendStatus;
  components: ServiceComponents;
};

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const PROBE_TIMEOUT_MS = 3_000;

type BackendHealth = {
  status?: unknown;
  database?: unknown;
  schema?: unknown;
  scheduler?: unknown;
  version?: unknown;
  statement_timeout_ms?: unknown;
};

// Checks de /health/ready del backend -> componente público. La lista es
// cerrada: un check nuevo del backend no se expone en público por
// accidente, y uno que desaparezca cuenta como no-ok (degradado), nunca
// como operativo por omisión.
const READINESS_COMPONENTS: ReadonlyArray<readonly [string, ServiceComponent]> = [
  ['database', 'database'],
  ['redis', 'redis'],
  ['qdrant', 'search'],
  ['object_storage', 'storage'],
  ['pool', 'pool'],
  ['queues', 'queues'],
  ['embeddings', 'embeddings'],
  ['llm', 'llm'],
  // Latidos del scheduler (watchdog, noticias, notificaciones): sin esta
  // fila «Tareas programadas» quedaba «Sin comprobar» y el agregado decia
  // «Operativo» igual, con ingestas de hacia dias.
  ['scheduler', 'scheduler'],
];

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

function schedulerOf(data: BackendHealth): { enabled?: unknown; running?: unknown } {
  return typeof data.scheduler === 'object' && data.scheduler !== null
    ? (data.scheduler as { enabled?: unknown; running?: unknown })
    : {};
}

/** Tareas programadas paradas conociéndolo: el global no puede decir «operativo». */
function schedulerStopped(data: BackendHealth): boolean {
  const scheduler = schedulerOf(data);
  return scheduler.enabled === true && scheduler.running === false;
}

function degradedReason(data: BackendHealth): string {
  if (data.database !== 'ok') return 'database';
  if (Array.isArray(data.schema) && data.schema.length > 0) return 'schema';
  if (schedulerStopped(data)) return 'scheduler';
  return 'degraded';
}

function baseComponents(engine: ComponentStatus): ServiceComponents {
  return {
    // La web es este frontend: si la sonda se está ejecutando, responde.
    web: 'ok',
    engine,
    database: 'unknown',
    schema: 'unknown',
    scheduler: 'unknown',
    redis: 'unknown',
    search: 'unknown',
    storage: 'unknown',
    pool: 'unknown',
    queues: 'unknown',
    embeddings: 'unknown',
    llm: 'unknown',
  };
}

type ProbeResponse = { status: number; data: Record<string, unknown> } | null;

async function fetchJson(path: string): Promise<ProbeResponse> {
  try {
    const res = await fetch(`${BACKEND_URL}${path}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    const data: unknown = await res.json().catch(() => null);
    return {
      status: res.status,
      data: typeof data === 'object' && data !== null ? (data as Record<string, unknown>) : {},
    };
  } catch {
    return null;
  }
}

/**
 * Componentes según readiness, o null si la respuesta no es el contrato
 * (inalcanzable, no-JSON, sin checks): no saber no es estar operativo.
 */
function readinessComponents(
  readiness: ProbeResponse,
): { components: Partial<ServiceComponents>; failing: ServiceComponent | null } | null {
  if (!readiness) return null;
  const checks = readiness.data.checks;
  if (typeof checks !== 'object' || checks === null) return null;
  if (readiness.data.status !== 'ready' && readiness.data.status !== 'degraded') return null;
  const raw = checks as Record<string, unknown>;
  const components: Partial<ServiceComponents> = {};
  let failing: ServiceComponent | null = null;
  for (const [check, component] of READINESS_COMPONENTS) {
    const ok = raw[check] === 'ok';
    components[component] = ok ? 'ok' : 'degraded';
    if (!ok && failing === null) failing = component;
  }
  return { components, failing };
}

async function probeBackendOnce(): Promise<PublicProbeResult> {
  const [health, readiness] = await Promise.all([
    fetchJson('/api/health'),
    fetchJson('/health/ready'),
  ]);
  const backend: BackendHealth = health?.data ?? {};
  const version = versionOf(backend);
  const statementTimeoutMs = statementTimeoutOf(backend);
  const ceiling = statementTimeoutMs === undefined ? {} : { statement_timeout_ms: statementTimeoutMs };
  const versionField = version ? { version } : {};
  const ready = readinessComponents(readiness);

  // Motor caído o con HTTP de error (p. ej. el 502 del proxy cuando el
  // contenedor no está): down, y los componentes internos quedan
  // `unknown` porque desde fuera no se pueden observar.
  if (!health || health.status < 200 || health.status >= 300) {
    return {
      status: 503,
      body: {
        status: 'down',
        ...versionField,
        reason: 'unreachable',
        components: baseComponents('down'),
      },
    };
  }

  const components: ServiceComponents = {
    ...baseComponents(backend.status === 'ok' ? 'ok' : 'degraded'),
    ...(ready?.components ?? {}),
  };
  // Health sí observa la BD (SELECT 1) y el esquema aunque readiness falle.
  if (backend.database === 'ok' && components.database === 'unknown') {
    components.database = 'ok';
  } else if (backend.database !== 'ok') {
    components.database = 'degraded';
  }
  // Sin lista de esquema no se afirma esquema sano: `unknown`, no `ok`.
  components.schema = Array.isArray(backend.schema)
    ? backend.schema.length > 0 ? 'degraded' : 'ok'
    : 'unknown';
  // Tareas programadas: manda el check de latidos de readiness (arriba).
  // Solo si readiness no trajo ese check se cae a lo que health observa:
  // parado conociéndolo es `down`; externo no observable es `unknown`, y
  // el agregado degrada abajo en vez de decir «Operativo» sin comprobar.
  const scheduler = schedulerOf(backend);
  if (components.scheduler === 'unknown') {
    components.scheduler =
      scheduler.running === true ? 'ok' : schedulerStopped(backend) ? 'down' : 'unknown';
  } else if (schedulerStopped(backend)) {
    components.scheduler = 'down';
  }

  // Readiness 503 = dependencia dura caída (BD o LLM en el backend):
  // el servicio no está degradado, está caído para el usuario.
  if (readiness && readiness.status === 503 && ready) {
    return {
      status: 503,
      body: {
        status: 'down',
        ...versionField,
        ...ceiling,
        reason: ready.failing ?? 'readiness',
        components,
      },
    };
  }

  if (backend.status !== 'ok') {
    return {
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: degradedReason(backend),
        components,
      },
    };
  }

  if (schedulerStopped(backend)) {
    return {
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: 'scheduler',
        components,
      },
    };
  }

  // Health ok pero readiness ilegible o con algún componente no-ok:
  // antes esto salía como «Operativo» y era falso.
  if (!ready) {
    return {
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: 'readiness',
        components,
      },
    };
  }
  if (ready.failing !== null) {
    return {
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: ready.failing,
        components,
      },
    };
  }
  // «Operativo» exige todos los componentes comprobados en ok: uno
  // `unknown` (tareas sin latido observable, esquema sin declarar) degrada
  // el agregado con su nombre, nunca se lee como todo normal.
  const unchecked = SERVICE_COMPONENTS.find((component) => components[component] !== 'ok');
  if (unchecked) {
    return {
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: unchecked,
        components,
      },
    };
  }

  return {
    status: 200,
    body: { status: 'ok', ...versionField, ...ceiling, components },
  };
}

async function probeBackend(): Promise<PublicProbeResult> {
  const result = await probeBackendOnce();
  const status = result.body.status;
  recordBackendStatus(status === 'ok' || status === 'degraded' ? status : 'down');
  return result;
}

/** Resultado completo de la sonda (cuerpo público + código HTTP). */
export function getBackendStatusProbe(): Promise<PublicProbeResult> {
  return cachedPublicProbe('backend-status', probeBackend);
}

export type BackendStatusSnapshot = ServiceStatus & { history: BackendStatusHistorySnapshot };

export async function getBackendStatusSnapshot(): Promise<BackendStatusSnapshot> {
  const service = await getServiceStatus();
  return { ...service, history: getBackendStatusHistory() };
}

function parseServiceStatus(body: Record<string, unknown>): ServiceStatus {
  const status: BackendStatus =
    body.status === 'ok' || body.status === 'degraded' ? body.status : 'down';
  const raw =
    typeof body.components === 'object' && body.components !== null
      ? (body.components as Record<string, unknown>)
      : {};
  const components = baseComponents(status === 'down' ? 'down' : 'unknown');
  for (const component of SERVICE_COMPONENTS) {
    const value = raw[component];
    if (value === 'ok' || value === 'degraded' || value === 'down' || value === 'unknown') {
      components[component] = value;
    }
  }
  return { status, components };
}

/**
 * Estado agregado + por componente, para pintar en servidor (/estado).
 * La sonda nunca rechaza: un backend caído es `down`, no una excepción
 * que tumbe la página que precisamente informa de la caída.
 */
export async function getServiceStatus(): Promise<ServiceStatus> {
  const { body } = await getBackendStatusProbe();
  return parseServiceStatus(body);
}

/** Solo el agregado, para quien no pinta componentes. */
export async function getBackendStatus(): Promise<BackendStatus> {
  return (await getServiceStatus()).status;
}
