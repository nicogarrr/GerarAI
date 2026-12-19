import { authComponentStatus, authRuntimeCheck } from '@/lib/system/auth-status';
import { APP_BUILD_SHA_SHORT } from '@/lib/config/brand';
import { getBackendStatusHistory, recordBackendStatus, type BackendStatusHistorySnapshot } from '@/lib/system/backend-status-history';
import { cachedPublicProbe, type PublicProbeResult } from '@/lib/system/public-probe-cache';
import { BackendStatusStabilizer } from '@/lib/system/backend-status-stability';
import { BACKEND_PROBE_TIMEOUT_MS, parseProbeSince } from '@/lib/system/status-probe-reading';
import { classifyStatusImpact, isStatusImpact, type StatusImpact } from '@/lib/system/status-impact';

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
 * - `components`: web, auth, engine, database, schema, scheduler, redis, search, storage, pool,
 *   queues, news, notifications, providers, embeddings, llm -> ok | degraded | down | unknown.
 *   `auth` (inicio de sesión) se comprueba por configuración válida sin
 *   credenciales (lib/system/auth-status): sin él, /estado decía «web
 *   operativa» con el login roto por orígenes de confianza.
 *   `unknown` es honesto: si el motor no responde no se afirma que
 *   Redis esté caído ni que esté sano, no se sabe. Noticias, notificaciones
 *   y proveedores salen de /api/health (latidos del planificador y frenos
 *   de proveedor): ingesta parada o proveedor con limites degrada, y sin
 *   latido consta `unknown`, nunca operativo.
 * - `freshness`: ultima ejecucion (ISO) de scheduler/noticias/notificaciones
 *   cuando consta; la pagina la pinta en hora de Madrid.
 * - `version` (`main-<sha>`, lista blanca) y `reason` cuando no es ok.
 * - `impact`: none | provider | service | outage (lib/system/
 *   status-impact). Separa la limitación de proveedor externo (cuota
 *   de IA conocida, proveedores de datos con límites, con el resto
 *   operativo) de la degradación del propio servicio y de la caída,
 *   que antes compartían el mismo «degraded» en el historial.
 * - `since` (ISO) solo en degradado/caído confirmado: desde cuándo consta
 *   ese estado en el historial, para que la banda global y /estado digan
 *   la misma hora. Sin confirmación no se inventa.
 * - `statement_timeout_ms` efectivo si es plausible (ver A15 abajo).
 *
 * Histéresis de publicación (lib/system/backend-status-stability): un
 * cambio ok/degradado o de componente degradado exige dos sondeos
 * reales consecutivos que abarquen 30 s antes de publicarse; la caída,
 * la salida de una caída y el primer sondeo del proceso se publican al
 * instante (retener el «down» desmentía a readiness y a la app). Sin ella un
 * check en el borde cambiaba el componente en cada ciclo de caché y
 * la banda aparecía/desaparecía según el sondeo que le tocara. El
 * historial cuenta comprobaciones confirmadas por clase de impacto
 * (la caída, al instante): no se maquilla, se deja de sumar parpadeos
 * y de mezclar cuota de proveedor con degradación del servicio.
 *
 * Coalescing + caché de 15 s (A14, lib/system/public-probe-cache): la
 * página y la ruta comparten la misma entrada `backend-status`, así que
 * pintar /estado en servidor no añade sondas contra el backend. Eran
 * 5 s y cada sondeo real cruza health + readiness + la sonda runtime de
 * auth: con la banda sondeando cada 60 s por pestaña y los usuarios
 * desfasados, el backend recibía la sonda casi en continuo justo cuando
 * estaba degradado. 15 s la reduce a un tercio; la banda ya tolera 60 s
 * de cadencia y /estado y los monitores no necesitan más frescura. La
 * puerta de despliegue usa /api/readiness, que conserva sus 5 s.
 */

export type BackendStatus = 'ok' | 'degraded' | 'down';
export type ComponentStatus = 'ok' | 'degraded' | 'down' | 'unknown';

export const SERVICE_COMPONENTS = [
  'web',
  'auth',
  'engine',
  'database',
  'schema',
  'scheduler',
  'redis',
  'search',
  'storage',
  'pool',
  'queues',
  'news',
  'notifications',
  'providers',
  'embeddings',
  'llm',
] as const;
export type ServiceComponent = (typeof SERVICE_COMPONENTS)[number];
export type ServiceComponents = Record<ServiceComponent, ComponentStatus>;

export type ProviderIssueReason = 'rate_limited' | 'circuit_open' | 'probing';
export type ProviderIssue = { key: string; name: string; reason: ProviderIssueReason };

export type ServiceStatus = {
  status: BackendStatus;
  /** Impacto para el usuario: proveedor externo, servicio o caída. */
  impact: StatusImpact;
  components: ServiceComponents;
  freshness: ComponentFreshness;
  /** Proveedores degradados con nombre y motivo (detalle real, sin TTL). */
  providerIssues: ProviderIssue[];
  /** Desde cuándo consta el estado no-ok (el `since` público) o null. */
  since: string | null;
};

// Lista blanca de proveedores nombrables en público (los carriles de
// precios/fundamentales del agregado, AGGREGATE_SOURCES en el backend):
// el nombre sale de aquí, nunca de una cadena libre del backend, y un
// proveedor nuevo no se expone por accidente.
const PROVIDER_NAMES: Record<string, string> = {
  yahoo_finance: 'Yahoo Finance',
  sec_edgar: 'SEC EDGAR',
  esef: 'ESEF (filings.xbrl.org)',
  ecb: 'European Central Bank (ECB)',
  ecb_data: 'BCE (Data Portal)',
  stooq: 'Stooq',
};

function providerIssuesOf(data: BackendHealth): ProviderIssue[] {
  const raw =
    typeof data.providers === 'object' && data.providers !== null
      ? (data.providers as Record<string, unknown>)
      : {};
  if (!Array.isArray(raw.affected)) return [];
  const issues: ProviderIssue[] = [];
  for (const entry of raw.affected) {
    if (typeof entry !== 'object' || entry === null) continue;
    const { key, reason } = entry as Record<string, unknown>;
    if (typeof key !== 'string' || !(key in PROVIDER_NAMES)) continue;
    if (reason !== 'rate_limited' && reason !== 'circuit_open' && reason !== 'probing') continue;
    if (issues.some((issue) => issue.key === key)) continue;
    issues.push({ key, name: PROVIDER_NAMES[key], reason });
  }
  return issues;
}

/** Ultima ejecucion constatada por componente con cadencia (ISO o null). */
export type ComponentFreshness = Partial<
  Record<'scheduler' | 'news' | 'notifications', { lastRunAt: string | null }>
>;

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
// Mismo presupuesto que /api/readiness (BACKEND_PROBE_TIMEOUT_MS): con
// 3 s aquí y 5 s allí, bajo presión de pool readiness decía ready y
// esta sonda «unreachable/down» sobre la misma respuesta lenta.
const PROBE_TIMEOUT_MS = BACKEND_PROBE_TIMEOUT_MS;

type BackendHealth = {
  status?: unknown;
  database?: unknown;
  schema?: unknown;
  scheduler?: unknown;
  freshness?: unknown;
  providers?: unknown;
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
  // Alembic en head (checks.schema del backend): esquema a medio migrar
  // degrada aunque SELECT 1 responda.
  ['schema', 'schema'],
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

function baseComponents(
  engine: ComponentStatus,
  auth: ComponentStatus = authComponentStatus(),
): ServiceComponents {
  return {
    // La web es este frontend: si la sonda se está ejecutando, responde.
    web: 'ok',
    // El acceso se conoce desde el frontend aunque el motor no responda:
    // sonda runtime en producción (handler de Better Auth), configuración
    // fuera de ella. No se finge ni ok ni caído.
    auth,
    engine,
    database: 'unknown',
    schema: 'unknown',
    scheduler: 'unknown',
    redis: 'unknown',
    search: 'unknown',
    storage: 'unknown',
    pool: 'unknown',
    queues: 'unknown',
    news: 'unknown',
    notifications: 'unknown',
    providers: 'unknown',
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
): {
  components: Partial<ServiceComponents>;
  failing: ServiceComponent | null;
  /** La IA consta degradada por cuota del proveedor, no por otro fallo. */
  llmQuota: boolean;
} | null {
  if (!readiness) return null;
  const checks = readiness.data.checks;
  if (typeof checks !== 'object' || checks === null) return null;
  // El backend puede declarar 503 con status propio («not_ready»): los
  // checks siguen siendo el contrato y se leen igual, sin fingir ok.
  const raw = checks as Record<string, unknown>;
  const components: Partial<ServiceComponents> = {};
  let failing: ServiceComponent | null = null;
  for (const [check, component] of READINESS_COMPONENTS) {
    const ok = raw[check] === 'ok';
    components[component] = ok ? 'ok' : 'degraded';
    if (!ok && failing === null) failing = component;
  }
  return {
    components,
    failing,
    // Solo la cuota declarada por el backend es limitación de
    // proveedor; un error de configuración de la IA (sin clave,
    // modelo no aprobado) es degradación del servicio.
    llmQuota: raw.llm === 'degraded:quota' || raw.llm === 'degraded:quota_unverified',
  };
}


const FRESHNESS_COMPONENTS = ['scheduler', 'news', 'notifications'] as const;

function isIsoDate(value: unknown): value is string {
  return typeof value === 'string' && !Number.isNaN(Date.parse(value));
}

/**
 * Frescura declarada por /api/health: estado por componente con cadencia y
 * su ultima ejecucion. Solo se propaga una fecha ISO valida; cualquier otra
 * cosa del backend no sale por la sonda publica.
 */
function freshnessOf(data: BackendHealth): {
  states: Partial<Record<(typeof FRESHNESS_COMPONENTS)[number], ComponentStatus>>;
  freshness: ComponentFreshness;
} {
  const raw =
    typeof data.freshness === 'object' && data.freshness !== null
      ? (data.freshness as Record<string, unknown>)
      : {};
  const states: Partial<Record<(typeof FRESHNESS_COMPONENTS)[number], ComponentStatus>> = {};
  const freshness: ComponentFreshness = {};
  for (const component of FRESHNESS_COMPONENTS) {
    const entry =
      typeof raw[component] === 'object' && raw[component] !== null
        ? (raw[component] as Record<string, unknown>)
        : {};
    states[component] =
      entry.state === 'ok' ? 'ok' : entry.state === 'stale' ? 'degraded' : 'unknown';
    freshness[component] = {
      lastRunAt: isIsoDate(entry.last_run_at) ? entry.last_run_at : null,
    };
  }
  return { states, freshness };
}

function providersOf(data: BackendHealth): ComponentStatus {
  const raw =
    typeof data.providers === 'object' && data.providers !== null
      ? (data.providers as Record<string, unknown>)
      : {};
  return raw.state === 'ok' ? 'ok' : raw.state === 'degraded' ? 'degraded' : 'unknown';
}


/**
 * Impacto del cuerpo ya construido: lo único no operativo consta como
 * proveedor solo si es la IA degradada por cuota declarada o los
 * proveedores de datos degradados por límites/freno. Un componente
 * `unknown` o degradado por otra causa es impacto del servicio.
 */
function impactOf(body: Record<string, unknown>, llmQuota: boolean): StatusImpact {
  const status = body.status === 'ok' || body.status === 'degraded' ? body.status : 'down';
  const raw =
    typeof body.components === 'object' && body.components !== null
      ? (body.components as Record<string, unknown>)
      : {};
  const nonOk = SERVICE_COMPONENTS.filter((component) => raw[component] !== 'ok');
  const providerLimited = SERVICE_COMPONENTS.filter((component) =>
    (component === 'providers' && raw.providers === 'degraded')
    || (component === 'llm' && raw.llm === 'degraded' && llmQuota));
  return classifyStatusImpact({ status, nonOkComponents: nonOk, providerLimitedComponents: providerLimited });
}

async function probeBackendOnce(): Promise<PublicProbeResult> {
  const [health, readiness, authCheck] = await Promise.all([
    fetchJson('/api/health'),
    fetchJson('/health/ready'),
    authRuntimeCheck().catch(() => 'error:runtime' as const),
  ]);
  const authStatus: ComponentStatus = authCheck === 'ok' ? 'ok' : 'degraded';
  const backend: BackendHealth = health?.data ?? {};
  const version = versionOf(backend);
  const statementTimeoutMs = statementTimeoutOf(backend);
  const ceiling = statementTimeoutMs === undefined ? {} : { statement_timeout_ms: statementTimeoutMs };
  const versionField = version ? { version } : {};
  const ready = readinessComponents(readiness);
  const finish = (result: PublicProbeResult): PublicProbeResult => ({
    ...result,
    body: { ...result.body, impact: impactOf(result.body, ready?.llmQuota ?? false) },
  });

  // Health caído/lento pero readiness responde: el motor NO está caído
  // (readiness acaba de sondear BD/Redis/Qdrant/...). Antes esta rama
  // descartaba readiness y /estado decía «motor caído» con 1/15
  // componentes en ok mientras /api/readiness decía ready y la app
  // servía: la inconsistencia que vio la auditoría. Se pinta lo que
  // readiness sí observó, el motor como degradado (su health no
  // responde en el presupuesto de la sonda) y el agregado degradado —o caído solo si
  // readiness declara la BD caída con 503, como en el camino normal—.
  if (!health || health.status < 200 || health.status >= 300) {
    if (ready) {
      const components: ServiceComponents = {
        ...baseComponents('degraded', authStatus),
        ...ready.components,
      };
      const databaseDown = readiness?.status === 503 && components.database !== 'ok';
      return finish({
        status: databaseDown ? 503 : 200,
        body: {
          status: databaseDown ? 'down' : 'degraded',
          ...versionField,
          reason: databaseDown ? (ready.failing ?? 'readiness') : 'health',
          components,
        },
      });
    }
    // Ni health ni readiness responden (p. ej. el 502 del proxy cuando
    // el contenedor no está): down, y los componentes internos quedan
    // `unknown` porque desde fuera no se pueden observar.
    return finish({
      status: 503,
      body: {
        status: 'down',
        ...versionField,
        reason: 'unreachable',
        components: baseComponents('down', authStatus),
      },
    });
  }

  const { states: freshnessStates, freshness } = freshnessOf(backend);
  const freshnessField = { freshness, providerIssues: providerIssuesOf(backend) };
  const components: ServiceComponents = {
    ...baseComponents(backend.status === 'ok' ? 'ok' : 'degraded', authStatus),
    ...(ready?.components ?? {}),
  };
  components.news = freshnessStates.news ?? 'unknown';
  components.notifications = freshnessStates.notifications ?? 'unknown';
  components.providers = providersOf(backend);
  // Health sí observa la BD (SELECT 1) y el esquema aunque readiness falle.
  if (backend.database === 'ok' && components.database === 'unknown') {
    components.database = 'ok';
  } else if (backend.database !== 'ok') {
    components.database = 'degraded';
  }
  // Sin lista de esquema no se afirma esquema sano: `unknown`, no `ok`.
  if (Array.isArray(backend.schema)) {
    // Issues de migración registrados degradan; sin issues, manda el
    // check.schema de readiness (Alembic en head) si vino: /api/health
    // solo conoce los errores de init_db, no la revisión actual.
    if (backend.schema.length > 0) components.schema = 'degraded';
    else if (components.schema === 'unknown') components.schema = 'ok';
  }
  // Tareas programadas: manda el check de latidos de readiness (arriba).
  // Solo si readiness no trajo ese check se cae a lo que health observa:
  // parado conociéndolo es `down`; externo no observable es `unknown`, y
  // el agregado degrada abajo en vez de decir «Operativo» sin comprobar.
  const scheduler = schedulerOf(backend);
  if (components.scheduler === 'unknown') {
    components.scheduler =
      scheduler.running === true || freshnessStates.scheduler === 'ok'
        ? 'ok'
        : schedulerStopped(backend) || freshnessStates.scheduler === 'degraded'
          ? 'down'
          : 'unknown';
  } else if (schedulerStopped(backend)) {
    components.scheduler = 'down';
  }

  // Readiness 503 solo es caída si falla una dependencia dura (la BD).
  // Con la cuota IA agotada el backend también responde 503 y el agregado
  // alternaba Caído/Degradado según la sonda: alarmista con el servicio
  // en pie. LLM/embeddings/proveedores degradan, no tumban.
  if (readiness && readiness.status === 503 && ready && components.database !== 'ok') {
    return finish({
      status: 503,
      body: {
        status: 'down',
        ...versionField,
        ...ceiling,
        reason: ready.failing ?? 'readiness',
        components,
        ...freshnessField,
      },
    });
  }

  if (backend.status !== 'ok') {
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: degradedReason(backend),
        components,
        ...freshnessField,
      },
    });
  }

  if (schedulerStopped(backend)) {
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: 'scheduler',
        components,
        ...freshnessField,
      },
    });
  }

  // Health ok pero readiness ilegible o con algún componente no-ok:
  // antes esto salía como «Operativo» y era falso.
  if (!ready) {
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: 'readiness',
        components,
        ...freshnessField,
      },
    });
  }
  if (ready.failing !== null) {
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: ready.failing,
        components,
        ...freshnessField,
      },
    });
  }
  // «Operativo» exige todos los componentes comprobados en ok: uno
  // `unknown` (tareas sin latido observable, esquema sin declarar) degrada
  // el agregado con su nombre, nunca se lee como todo normal.
  // Frontend y backend en builds distintos (swap a medias): degradado con
  // nombre propio, nunca «operativo». Sin SHA horneado (local) o sin
  // versión del backend no se afirma ni se degrada por esto: readiness
  // público sí exige evidencia (checks.version).
  const backendSha = version?.replace(/^main-/, '');
  if (
    APP_BUILD_SHA_SHORT && backendSha && backendSha !== 'unknown'
    && !backendSha.startsWith(APP_BUILD_SHA_SHORT)
    && !APP_BUILD_SHA_SHORT.startsWith(backendSha)
  ) {
    components.web = 'degraded';
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: 'version',
        components,
        ...freshnessField,
      },
    });
  }
  const unchecked = SERVICE_COMPONENTS.find((component) => components[component] !== 'ok');
  if (unchecked) {
    return finish({
      status: 200,
      body: {
        status: 'degraded',
        ...versionField,
        ...ceiling,
        reason: unchecked,
        components,
        ...freshnessField,
      },
    });
  }

  return finish({
    status: 200,
    body: { status: 'ok', ...versionField, ...ceiling, components, ...freshnessField },
  });
}

const stabilizer = new BackendStatusStabilizer();

/** Solo para tests: cada caso parte sin estado publicado anterior. */
export function resetBackendStatusStabilityForTests(): void {
  stabilizer.reset();
}

async function probeBackend(): Promise<PublicProbeResult> {
  const raw = await probeBackendOnce();
  const rawStatus = raw.body.status;
  recordBackendStatus(
    rawStatus === 'ok' || rawStatus === 'degraded' ? rawStatus : 'down',
    raw.body.impact === 'provider' ? 'provider' : 'service',
  );
  const { result, sinceMs } = stabilizer.observe(raw, Date.now());
  const status = result.body.status;
  if ((status === 'degraded' || status === 'down') && sinceMs !== null) {
    // El historial persistido puede conocer un inicio anterior a este
    // proceso; si su última transición confirmada es este mismo estado
    // y es más antigua, manda ella. Si aún no ha confirmado (su regla
    // es más lenta), el estabilizador ya sabe desde cuándo consta y
    // el `since` no entra y sale entre sondeos.
    const latest = getBackendStatusHistory().transitions[0];
    const historySince = latest && latest.status === status && Date.parse(latest.at) < sinceMs
      ? latest.at
      : null;
    const since = historySince ?? new Date(sinceMs).toISOString();
    return { ...result, body: { ...result.body, since } };
  }
  return result;
}

/** Ventana de coalescing de esta sonda; ver la cabecera del módulo. */
export const BACKEND_STATUS_CACHE_MS = 15_000;

/** Resultado completo de la sonda (cuerpo público + código HTTP). */
export function getBackendStatusProbe(): Promise<PublicProbeResult> {
  return cachedPublicProbe('backend-status', probeBackend, BACKEND_STATUS_CACHE_MS);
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
  const rawFreshness =
    typeof body.freshness === 'object' && body.freshness !== null
      ? (body.freshness as Record<string, unknown>)
      : {};
  const freshness: ComponentFreshness = {};
  for (const component of FRESHNESS_COMPONENTS) {
    const entry =
      typeof rawFreshness[component] === 'object' && rawFreshness[component] !== null
        ? (rawFreshness[component] as Record<string, unknown>)
        : null;
    if (entry) {
      freshness[component] = {
        lastRunAt: isIsoDate(entry.lastRunAt) ? entry.lastRunAt : null,
      };
    }
  }
  const providerIssues = providerIssuesOf({ providers: { affected: body.providerIssues } });
  // Titular honesto aunque el cuerpo venga de una sonda anterior o
  // inconsistente: «ok» con algún componente no-ok (login o IA
  // degradados) se lee degradado, nunca operativo.
  const honestStatus: BackendStatus =
    status === 'ok' && SERVICE_COMPONENTS.some((component) => components[component] !== 'ok')
      ? 'degraded'
      : status;
  // La misma hora que publica el cuerpo para la banda global: /estado
  // la pinta en el SSR sin esperar a su refresco ni derivarla del
  // historial, que confirma más tarde y decía otra hora.
  const since = honestStatus === 'ok' ? null : parseProbeSince(body);
  // Sin `impact` en el cuerpo (sonda anterior) se deriva de forma
  // conservadora: una IA degradada sin cuota declarada no se
  // reclasifica como proveedor.
  const impact = isStatusImpact(body.impact) && !(honestStatus === 'ok' && body.impact !== 'none')
    ? body.impact
    : impactOf({ status: honestStatus, components }, false);
  return { status: honestStatus, impact, components, freshness, providerIssues, since };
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
