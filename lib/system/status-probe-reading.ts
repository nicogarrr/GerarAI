/**
 * Lectura cliente de la sonda pública (/api/backend-status), compartida
 * por la banda global y por /estado para que ambas digan lo mismo con
 * la misma evidencia.
 *
 * Solo el cuerpo con contrato confirma un estado: un 5xx del proxy sin
 * JSON de la sonda, un timeout del navegador o una respuesta ilegible
 * NO son una caída confirmada, son «sin comprobar» (`unknown`). Antes
 * la banda pintaba «caído» ante cualquier 5xx y «sin comprobar» al
 * primer sondeo fallido, y /estado borraba el estado bueno del SSR al
 * primer refresco fallido: el primer pintado podía anunciar una caída
 * que la propia sonda —la fuente de /estado— no había confirmado.
 *
 * Un `unknown` suelto tampoco sustituye al último estado conocido (ni
 * se pinta si aún no hay ninguno): hacen falta dos lecturas seguidas
 * sin confirmar, con un reintento corto entre ellas para no esperar
 * al sondeo del minuto si de verdad no se puede comprobar.
 */

export type ClientProbeStatus = 'ok' | 'degraded' | 'down' | 'unknown';

/**
 * Presupuestos anidados de UNA sola sonda (2026-12-18): readiness decía
 * «ready 12/12» mientras /api/backend-status seguía «down» porque cada
 * ruta medía el mismo /health/ready con un reloj distinto (5 s frente a
 * 3 s, bajo presión de pool la respuesta cae entre ambos) y la banda
 * abortaba a los 5 s, justo cuando la sonda servidor aún podía
 * responder. Una sola fuente exige un solo presupuesto servidor para
 * readiness y backend-status, y un presupuesto cliente mayor que lo
 * contiene: si el cliente aborta antes, pinta «sin comprobar» sobre un
 * estado que el servidor estaba a punto de confirmar.
 */
export const BACKEND_PROBE_TIMEOUT_MS = 5_000;

/** Cliente (banda y /estado): contiene al presupuesto servidor + red. */
export const PROBE_CLIENT_TIMEOUT_MS = 8_000;

/** Cadencia de refresco cliente compartida por banda y /estado. La
 * caché servidor de 15 s coalesce pestañas: sondear cada 60 s no
 * amplifica contra el motor, y /estado ya no se queda con el estado
 * del SSR para siempre tras una recuperación. */
export const PROBE_POLL_MS = 60_000;

/** Lecturas seguidas sin confirmar antes de pintar «sin comprobar». */
export const PROBE_UNKNOWN_CONFIRMATIONS = 2;

/** Reintento corto tras la primera lectura sin confirmar. */
export const PROBE_CONFIRM_RETRY_MS = 8_000;

/**
 * Estado confirmado por el cuerpo de la sonda, o `unknown` si la
 * respuesta no trae el contrato (5xx de proxy, HTML, JSON ajeno…).
 * El código HTTP no confirma nada por sí solo: la sonda declara la
 * caída en el cuerpo (`status: 'down'`, con su `since`) y un 502 sin
 * ese cuerpo puede ser un parpadeo del borde con el servicio en pie.
 */
export function classifyProbeResponse(data: unknown): ClientProbeStatus {
    if (!data || typeof data !== 'object' || !('status' in data)) return 'unknown';
    const status = (data as { status?: unknown }).status;
    return status === 'ok' || status === 'degraded' || status === 'down'
        ? status
        : 'unknown';
}

/**
 * Desde cuándo consta el estado en el servidor (ISO), validado: sin
 * `since` del servidor no se inventa ninguna hora, y un instante
 * futuro (reloj del servidor adelantado) confundiría más que no
 * pintar hora; un minuto de margen absorbe el desfase normal. Es la
 * misma hora para la banda y para /estado porque sale del mismo
 * campo de la misma sonda.
 */
export function parseProbeSince(data: unknown, nowMs: number = Date.now()): string | null {
    if (!data || typeof data !== 'object' || !('since' in data)) return null;
    const raw = (data as { since?: unknown }).since;
    if (typeof raw !== 'string') return null;
    const at = Date.parse(raw);
    return Number.isNaN(at) || at > nowMs + 60_000 ? null : raw;
}
