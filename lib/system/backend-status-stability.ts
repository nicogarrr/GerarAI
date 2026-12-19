/**
 * Histéresis del estado público publicado (banda global, /estado y
 * monitores comparten sonda): el historial ya exigía dos sondeos y un
 * minuto para anotar una transición, pero el estado VIVO no tenía
 * ninguna confirmación. Un check que oscila en el borde (pool/queues
 * bajo presión, un proveedor entre rate_limited y probing, readiness
 * que un sondeo tarda >3 s y al siguiente responde) cambiaba el
 * componente degradado en cada expiración de la caché de 15 s, y la
 * banda —que sondea cada 60 s y suprime el degradado solo-IA—
 * aparecía y desaparecía según el sondeo que le tocara, con el
 * `since` entrando y saliendo al no casar con la transición
 * confirmada del historial.
 *
 * Regla general, sin nombres de componente:
 * - El primer sondeo del proceso se publica tal cual: no hay verdad
 *   anterior que proteger y tras un despliegue el estado real debe
 *   verse ya.
 * - Una CAÍDA se publica al instante: esconderla tras una confirmación
 *   sería maquillar el caso grave. Y SALIR de una caída también: la
 *   sonda cruda cruza health + readiness, así que un sondeo no-caído
 *   ya es evidencia de que el motor responde; retener el «down»
 *   publicado hasta dos sondeos que abarquen 30 s dejaba
 *   /api/backend-status en 503 «caído desde…» minutos después de que
 *   readiness dijera ready 12/12 y la app sirviera (2026-12-18), y un
 *   sondeo caído intercalado reiniciaba la confirmación de la
 *   recuperación para siempre. La histéresis protege del parpadeo
 *   ok/degradado y de componente, no sostiene una caída desmentida:
 *   la caché de 15 s ya acota a un cambio publicado por ventana.
 * - Cualquier otro cambio de la huella publicada (ok <-> degradado,
 *   qué componentes están no-ok, qué proveedores y por qué) exige
 *   verse en dos sondeos reales consecutivos que abarquen al menos
 *   CONFIRM_MS. Alternar entre dos huellas nunca confirma ninguna:
 *   se sigue publicando la última estable.
 * - Mientras un cambio espera confirmación se publica la huella
 *   anterior, pero con los campos volátiles frescos (frescura de
 *   latidos, versión, techo por consulta): congelar también eso
 *   haría que /estado pintara latidos viejos por un parpadeo ajeno.
 *
 * Límite conocido: el estado vive en el proceso, como la caché de la
 * sonda y el historial sin fichero. Con dos frontends sirviendo a la
 * vez cada uno estabiliza lo que él sondea; no se inventa un estado
 * compartido sin una fuente común.
 */

export type StableProbeResult = {
    status: number;
    body: Record<string, unknown>;
};

export type StabilizedProbe = {
    result: StableProbeResult;
    /** Desde cuándo consta el estado publicado no-ok (ms) o null si ok. */
    sinceMs: number | null;
};

/**
 * Dos sondeos reales distan como mínimo la caché de la sonda (15 s);
 * 30 s de abarque exige que el cambio sobreviva a más de un ciclo de
 * caché sin retrasar un degradado real más allá del siguiente sondeo
 * de la banda (60 s).
 */
export const STATUS_CHANGE_CONFIRM_MS = 30_000;

// Campos que no forman parte de la huella y se refrescan aunque el
// cambio de estado espere confirmación.
const VOLATILE_FIELDS = ['freshness', 'version', 'statement_timeout_ms'] as const;

function statusOf(result: StableProbeResult): string {
    const status = result.body.status;
    return status === 'ok' || status === 'degraded' || status === 'down' ? status : 'down';
}

/**
 * Huella de lo que el usuario ve: estado, motivo, componentes no-ok
 * con su valor y proveedores afectados con su motivo. La frescura y
 * la versión cambian sin que cambie el diagnóstico y quedan fuera.
 */
export function statusFingerprint(result: StableProbeResult): string {
    const body = result.body;
    const components =
        typeof body.components === 'object' && body.components !== null
            ? Object.entries(body.components as Record<string, unknown>)
                .filter(([, value]) => value !== 'ok')
                .map(([name, value]) => `${name}=${String(value)}`)
                .sort()
            : [];
    const providers = Array.isArray(body.providerIssues)
        ? body.providerIssues
            .map((issue) => {
                const entry = issue as Record<string, unknown>;
                return `${String(entry.key)}:${String(entry.reason)}`;
            })
            .sort()
        : [];
    const reason = typeof body.reason === 'string' ? body.reason : '';
    // El impacto forma parte de la huella: la IA degradada por cuota y
    // la IA degradada por otro fallo comparten componente y motivo,
    // pero no impacto; sin esto se seguiría publicando «proveedor»
    // cuando la causa ya es del servicio.
    const impact = typeof body.impact === 'string' ? body.impact : '';
    return [statusOf(result), reason, impact, components.join(','), providers.join(',')].join('|');
}

type Published = {
    fingerprint: string;
    status: string;
    result: StableProbeResult;
    sinceMs: number | null;
};

export class BackendStatusStabilizer {
    private published: Published | null = null;
    private pending: { fingerprint: string; count: number; firstSeenMs: number } | null = null;

    reset(): void {
        this.published = null;
        this.pending = null;
    }

    observe(result: StableProbeResult, nowMs: number): StabilizedProbe {
        const fingerprint = statusFingerprint(result);
        const status = statusOf(result);
        const current = this.published;

        if (current && current.fingerprint === fingerprint) {
            this.pending = null;
            current.result = result;
            return { result, sinceMs: current.sinceMs };
        }

        // Sin verdad anterior, caída o salida de una caída: se publica
        // ya. El `since` de una caída (o del degradado que la sucede)
        // es su primer sondeo, no el del estado anterior.
        if (!current || status === 'down' || current.status === 'down') {
            return this.publish(result, fingerprint, status, status === 'ok' ? null : nowMs);
        }

        const pending = this.pending?.fingerprint === fingerprint ? this.pending : null;
        const count = pending ? pending.count + 1 : 1;
        const firstSeenMs = pending ? pending.firstSeenMs : nowMs;
        if (count >= 2 && nowMs - firstSeenMs >= STATUS_CHANGE_CONFIRM_MS) {
            // Degradado que cambia de componente: el aviso lleva desde
            // el degradado original, no se reinicia la hora. Cambio de
            // clase (ok->degradado, caído->degradado): desde el primer
            // sondeo del nuevo estado, no desde el que confirma.
            const sinceMs = status === 'ok'
                ? null
                : status === 'degraded' && current.status === 'degraded' && current.sinceMs !== null
                    ? current.sinceMs
                    : firstSeenMs;
            return this.publish(result, fingerprint, status, sinceMs);
        }

        this.pending = { fingerprint, count, firstSeenMs };
        const held: StableProbeResult = {
            status: current.result.status,
            body: { ...current.result.body },
        };
        for (const field of VOLATILE_FIELDS) {
            if (field in result.body) held.body[field] = result.body[field];
            else delete held.body[field];
        }
        return { result: held, sinceMs: current.sinceMs };
    }

    private publish(
        result: StableProbeResult,
        fingerprint: string,
        status: string,
        sinceMs: number | null,
    ): StabilizedProbe {
        this.published = { fingerprint, status, result, sinceMs };
        this.pending = null;
        return { result, sinceMs };
    }
}
