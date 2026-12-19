/**
 * Historial del estado público (/estado): transiciones y recuento de
 * comprobaciones confirmadas en una ventana móvil de 30 días. Solo se anota
 * cuando la sonda se ejecuta de verdad (la caché de la sonda coalesce consultas).
 *
 * Definición del recuento (la página lo declara tal cual): son
 * comprobaciones confirmadas de los últimos 30 días, separadas en sin
 * limitaciones / solo limitación de proveedor externo (cuota de IA o
 * límites de datos, con el resto operativo) / limitaciones del
 * servicio / caídas. NO se publica un porcentaje: la cadencia de la
 * sonda depende de visitas y monitores, no de un reloj fijo, y un
 * «68,7 % operativas» se leía como disponibilidad aunque buena parte
 * del resto fuera cuota de terceros. Tampoco es un compromiso de
 * disponibilidad (SLA).
 * Antes los contadores eran acumulativos desde el arranque o el primer
 * registro guardado: la ventana crecía sin límite, un incidente reciente se
 * diluía entre meses de comprobaciones y la cifra no era interpretable
 * ni comparable entre visitas.
 *
 * La ventana se guarda en cubos horarios (máx. ~721): basta para una ventana
 * de 30 días sin guardar cada comprobación. Un cubo cuenta entero si su hora
 * cae dentro de la ventana, así que el borde tiene una precisión de una hora.
 *
 * Persistencia sin migración: si el operador define
 * GERARAI_STATUS_HISTORY_FILE apuntando a un volumen que sobreviva al
 * contenedor web, el historial se carga de ese JSON al arrancar y se guarda
 * (escritura atómica, como mucho una por minuto salvo transición) para que
 * un despliegue no reinicie la ventana a «1 comprobación». Sin esa variable
 * —o si el fichero no se puede leer/escribir— el registro vive en memoria
 * del proceso y la página lo dice tal cual (`persistent: false`).
 * Un fichero guardado por una versión anterior (contadores acumulativos sin
 * cubos) conserva total, ventana declarada y transiciones, pero su desglose
 * NO se reparte en la ventana de 30 días: no consta cuándo fue cada
 * comprobación y repartirlo sería inventar el pasado. El recuento de la ventana vuelve
 * cuando se acumulan comprobaciones nuevas.
 */

import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';

export type BackendStatusValue = 'ok' | 'degraded' | 'down';

export type StatusTransition = { status: BackendStatusValue; at: string };

/** Ventana móvil del recuento público de /estado, en días. */
export const STATUS_HISTORY_WINDOW_DAYS = 30;

export type BackendStatusHistorySnapshot = {
    /** Primera comprobación registrada (ISO) o null. */
    since: string | null;
    /** Última comprobación registrada (ISO) o null. */
    checkedAt: string | null;
    /** Comprobaciones reales de la sonda desde `since` (sin aciertos de caché). */
    checks: number;
    /** De ellas, cuántas dijeron operativo. */
    okChecks: number;
    /** Días de la ventana móvil del desglose (STATUS_HISTORY_WINDOW_DAYS). */
    windowDays: number;
    /** Comprobaciones confirmadas dentro de la ventana. */
    windowChecks: number;
    /** Desglose de la ventana; ok + degradadas + caídas = windowChecks. */
    windowOkChecks: number;
    /** Total degradado de la ventana (proveedor + servicio + sin clasificar). */
    windowDegradedChecks: number;
    /** Degradadas solo por proveedor externo (cuota IA / límites de datos). */
    windowProviderChecks: number;
    /** Degradadas con algún componente propio afectado o sin comprobar. */
    windowServiceDegradedChecks: number;
    /** Degradadas registradas antes de separar proveedor/servicio: no se
     *  reparten a posteriori porque no consta la causa de cada una. */
    windowUnclassifiedDegradedChecks: number;
    windowDownChecks: number;
    /** Cambios de estado, del más reciente al más antiguo. */
    transitions: StatusTransition[];
    /** true solo si el registro se está guardando en disco (volumen). */
    persistent: boolean;
};

const MAX_TRANSITIONS = 20;
// Una transición exige dos sondeos seguidos Y al menos un minuto en el
// nuevo estado: con la caché de la sonda, dos sondeos pueden ser segundos de
// parpadeo (timeout transitorio) y el historial alternaba
// degradado/caído/degradado sin que hubiera cambiado nada real.
const TRANSITION_CONFIRM_MS = 60_000;
// Como mucho una comprobación contada por minuto: la sonda se dispara
// con visitas (caché de 15 s, banda de 60 s por pestaña), así que sin
// este tope un minuto con mucho tráfico pesaba más que una hora
// tranquila en el recuento. Una caída nueva cuenta al instante aunque
// el minuto no haya pasado: el tope ordena el recuento, no esconde
// una caída real.
const COUNT_MIN_INTERVAL_MS = 60_000;
// Si el sondeo anterior es de hace más de 5 min (cadencia del monitor),
// la clase confirmada caduca: exigir confirmación a un sondeo aislado
// tras horas sin visitas dejaría el recuento vacío pese a constar el
// estado actual. La histéresis filtra parpadeos entre sondeos
// seguidos, no sondeos aislados.
const CONFIRMED_CLASS_MAX_GAP_MS = 5 * 60_000;
const STATUS_CLASSES = new Set<string>(['ok', 'provider', 'service', 'down']);
const HOUR_MS = 60 * 60 * 1_000;
const WINDOW_MS = STATUS_HISTORY_WINDOW_DAYS * 24 * HOUR_MS;
// Cubos horarios de la ventana más el margen de poda: un fichero con más
// cubos no es de esta versión y no se carga como ventana.
const MAX_BUCKETS = STATUS_HISTORY_WINDOW_DAYS * 24 + 2;

type HourBucket = {
    hour: string;
    ok: number;
    /** Degradadas sin clasificar (solo registros anteriores a la separación). */
    degraded: number;
    down: number;
    provider: number;
    service: number;
};

/** Clase que cuenta el historial: el degradado se separa por impacto. */
export type BackendStatusClass = 'ok' | 'provider' | 'service' | 'down';

/**
 * Transiciones para pintar: sin duplicados consecutivos del mismo
 * estado (historiales guardados por versiones anteriores los traen).
 * De cada racha se conserva la más antigua, que es desde cuándo dura
 * ese estado. No se borran estados breves distintos: las caídas cortas
 * ya cuentan en el recuento y ocultarlas sería maquillar.
 */
export function collapseStatusTransitions(
    transitions: readonly StatusTransition[],
): StatusTransition[] {
    const collapsed: StatusTransition[] = [];
    for (const transition of transitions) {
        const previous = collapsed[collapsed.length - 1];
        if (previous?.status === transition.status) {
            collapsed[collapsed.length - 1] = transition;
        } else {
            collapsed.push(transition);
        }
    }
    return collapsed;
}
const WRITE_THROTTLE_MS = 60_000;
const STATUSES = new Set<string>(['ok', 'degraded', 'down']);

function isIso(value: unknown): value is string {
    return typeof value === 'string' && !Number.isNaN(Date.parse(value));
}

function isCount(value: unknown): value is number {
    return typeof value === 'number' && Number.isInteger(value) && value >= 0;
}

function hourStartMs(atMs: number): number {
    return Math.floor(atMs / HOUR_MS) * HOUR_MS;
}

export class BackendStatusHistory {
    private since: string | null = null;
    private checkedAt: string | null = null;
    private checks = 0;
    private okChecks = 0;
    private buckets: HourBucket[] = [];
    // Histéresis de transiciones: un solo sondeo caído entre degradados
    // (timeout transitorio) hacía alternar caído/degradado en el historial.
    // La transición se anota al segundo sondeo seguido en el nuevo estado;
    // el estado actual que pinta la página sigue siendo el de la sonda.
    private pendingTransition: { status: BackendStatusValue; count: number; sinceMs: number } | null = null;
    // Histéresis del recuento: solo cuentan estados confirmados (dos
    // sondeos seguidos de la misma clase que abarquen un minuto, como
    // las transiciones), salvo la caída, que cuenta al primer sondeo.
    // Antes cada sondeo crudo contaba y un parpadeo degradado de
    // segundos —o una ráfaga de visitas durante un incidente— inflaba
    // el «con limitaciones» de 30 días.
    private confirmedClass: BackendStatusClass | null = null;
    private pendingClass: { statusClass: BackendStatusClass; count: number; sinceMs: number } | null = null;
    private lastCountedMs: number | null = null;
    private lastRecordedMs: number | null = null;
    private transitions: StatusTransition[] = [];
    private loaded = false;
    private persistent = false;
    private lastWriteMs = 0;

    constructor(private readonly filePath: string | null = process.env.GERARAI_STATUS_HISTORY_FILE?.trim() || null) {}

    private load(): void {
        if (this.loaded) return;
        this.loaded = true;
        if (!this.filePath) return;
        try {
            const raw: unknown = JSON.parse(readFileSync(this.filePath, 'utf8'));
            if (typeof raw !== 'object' || raw === null) return;
            const data = raw as Record<string, unknown>;
            const checks = data.checks;
            const okChecks = data.okChecks;
            if (!isIso(data.since) || !isIso(data.checkedAt)) return;
            if (!isCount(checks)) return;
            if (!isCount(okChecks) || okChecks > checks) return;
            if (!Array.isArray(data.transitions)) return;
            const transitions: StatusTransition[] = [];
            for (const entry of data.transitions.slice(0, MAX_TRANSITIONS)) {
                if (typeof entry !== 'object' || entry === null) return;
                const { status, at } = entry as Record<string, unknown>;
                if (typeof status !== 'string' || !STATUSES.has(status) || !isIso(at)) return;
                transitions.push({ status: status as BackendStatusValue, at });
            }
            this.since = data.since;
            this.checkedAt = data.checkedAt;
            this.checks = checks;
            this.okChecks = okChecks;
            this.buckets = this.parseBuckets(data.buckets);
            this.transitions = transitions;
            // Histéresis guardada: sin ella cada despliegue contaría el
            // primer sondeo sin confirmar. Un fichero anterior no la
            // trae y parte sin clase confirmada, como antes.
            if (typeof data.confirmedClass === 'string' && STATUS_CLASSES.has(data.confirmedClass)) {
                this.confirmedClass = data.confirmedClass as BackendStatusClass;
            }
            if (typeof data.lastCountedMs === 'number' && Number.isFinite(data.lastCountedMs)) {
                this.lastCountedMs = data.lastCountedMs;
            }
            if (typeof data.lastRecordedMs === 'number' && Number.isFinite(data.lastRecordedMs)) {
                this.lastRecordedMs = data.lastRecordedMs;
            }
            this.persistent = true;
        } catch {
            // Sin fichero todavía (primer arranque) o ilegible: se parte de
            // memoria y el primer guardado dirá si el volumen es escribible.
        }
    }

    /** Cubos guardados válidos; cualquier otra cosa se descarta entera. */
    private parseBuckets(raw: unknown): HourBucket[] {
        if (!Array.isArray(raw) || raw.length > MAX_BUCKETS) return [];
        const buckets: HourBucket[] = [];
        for (const entry of raw) {
            if (typeof entry !== 'object' || entry === null) return [];
            const { hour, ok, degraded, down, provider, service } = entry as Record<string, unknown>;
            if (!isIso(hour) || Date.parse(hour) % HOUR_MS !== 0) return [];
            if (!isCount(ok) || !isCount(degraded) || !isCount(down)) return [];
            // Cubos anteriores a la separación proveedor/servicio: su
            // `degraded` queda sin clasificar, no se reparte inventando
            // causas. Un valor presente pero inválido invalida el cubo.
            if (provider !== undefined && !isCount(provider)) return [];
            if (service !== undefined && !isCount(service)) return [];
            buckets.push({
                hour, ok, degraded, down,
                provider: provider ?? 0,
                service: service ?? 0,
            });
        }
        return buckets;
    }

    private pruneBuckets(nowMs: number): void {
        const oldestKept = nowMs - WINDOW_MS - HOUR_MS;
        this.buckets = this.buckets.filter((bucket) => Date.parse(bucket.hour) > oldestKept);
    }

    private windowSums(nowMs: number): {
        ok: number; degraded: number; down: number; provider: number; service: number;
    } {
        const sums = { ok: 0, degraded: 0, down: 0, provider: 0, service: 0 };
        for (const bucket of this.buckets) {
            const hourMs = Date.parse(bucket.hour);
            if (hourMs > nowMs - WINDOW_MS && hourMs <= nowMs) {
                sums.ok += bucket.ok;
                sums.degraded += bucket.degraded;
                sums.down += bucket.down;
                sums.provider += bucket.provider;
                sums.service += bucket.service;
            }
        }
        return sums;
    }

    private persist(nowMs: number, force: boolean): void {
        if (!this.filePath) return;
        if (!force && nowMs - this.lastWriteMs < WRITE_THROTTLE_MS) return;
        try {
            mkdirSync(dirname(this.filePath), { recursive: true });
            const tmp = `${this.filePath}.tmp`;
            writeFileSync(tmp, JSON.stringify({
                since: this.since,
                checkedAt: this.checkedAt,
                checks: this.checks,
                okChecks: this.okChecks,
                buckets: this.buckets,
                transitions: this.transitions,
                confirmedClass: this.confirmedClass,
                lastCountedMs: this.lastCountedMs,
                lastRecordedMs: this.lastRecordedMs,
            }));
            renameSync(tmp, this.filePath);
            this.lastWriteMs = nowMs;
            this.persistent = true;
        } catch {
            // Volumen no escribible: el historial sigue en memoria y la
            // página no afirma persistencia que no tiene.
            this.persistent = false;
        }
    }

    /**
     * Anota un sondeo real. `degradedClass` separa el degradado solo de
     * proveedor externo del degradado del servicio; sin clase consta
     * servicio (no saber la causa no se reclasifica como proveedor).
     *
     * El recuento lleva histéresis: un cambio de clase solo cuenta
     * cuando se confirma (dos sondeos seguidos que abarquen un
     * minuto), salvo la caída, que cuenta al primer sondeo para no
     * esconderla. El estado vivo que pinta /estado no espera a esta
     * confirmación: la histéresis es del historial, no de la alerta.
     * Y como mucho cuenta una comprobación por minuto (ver
     * COUNT_MIN_INTERVAL_MS), con la caída nueva exenta del tope.
     */
    record(
        status: BackendStatusValue,
        at: Date = new Date(),
        degradedClass: 'provider' | 'service' = 'service',
    ): void {
        this.load();
        const iso = at.toISOString();
        const atMs = at.getTime();
        this.since ??= iso;
        this.checkedAt = iso;
        const statusClass: BackendStatusClass =
            status === 'degraded' ? degradedClass : status;

        let counts = false;
        if (
            this.lastRecordedMs !== null
            && atMs - this.lastRecordedMs > CONFIRMED_CLASS_MAX_GAP_MS
        ) {
            this.confirmedClass = null;
            this.pendingClass = null;
        }
        this.lastRecordedMs = atMs;
        if (this.confirmedClass === null) {
            // Primer sondeo del registro: no hay verdad anterior que
            // proteger y el estado real debe constar ya.
            this.confirmedClass = statusClass;
            counts = true;
        } else if (statusClass === 'down') {
            counts = this.confirmedClass !== 'down'
                || this.lastCountedMs === null
                || atMs - this.lastCountedMs >= COUNT_MIN_INTERVAL_MS;
            this.confirmedClass = 'down';
            this.pendingClass = null;
        } else if (statusClass === this.confirmedClass) {
            this.pendingClass = null;
            counts = this.lastCountedMs === null
                || atMs - this.lastCountedMs >= COUNT_MIN_INTERVAL_MS;
        } else {
            const pending = this.pendingClass?.statusClass === statusClass
                ? this.pendingClass : null;
            const count = pending ? pending.count + 1 : 1;
            const sinceMs = pending ? pending.sinceMs : atMs;
            if (count >= 2 && atMs - sinceMs >= TRANSITION_CONFIRM_MS) {
                this.confirmedClass = statusClass;
                this.pendingClass = null;
                counts = true;
            } else {
                this.pendingClass = { statusClass, count, sinceMs };
            }
        }
        if (counts) {
            this.checks += 1;
            if (status === 'ok') this.okChecks += 1;
            this.lastCountedMs = atMs;
            const hour = new Date(hourStartMs(atMs)).toISOString();
            let bucket = this.buckets.find((entry) => entry.hour === hour);
            if (!bucket) {
                bucket = { hour, ok: 0, degraded: 0, down: 0, provider: 0, service: 0 };
                this.buckets.push(bucket);
            }
            bucket[statusClass] += 1;
            this.pruneBuckets(atMs);
        }
        const current = this.transitions[0]?.status;
        let transitioned = false;
        // La transición se fecha en el PRIMER sondeo del nuevo estado, no
        // en el que la confirma: fecharla al confirmar la atrasaba un
        // minuto o más y «desde cuándo» salía tarde en /estado y la banda.
        let transitionAtMs = atMs;
        if (current === status) {
            this.pendingTransition = null;
        } else if (current === undefined) {
            transitioned = true;
        } else {
            const pending = this.pendingTransition?.status === status
                ? this.pendingTransition : null;
            const count = pending ? pending.count + 1 : 1;
            const sinceMs = pending ? pending.sinceMs : atMs;
            if (count >= 2 && atMs - sinceMs >= TRANSITION_CONFIRM_MS) {
                transitioned = true;
                transitionAtMs = sinceMs;
                this.pendingTransition = null;
            } else {
                this.pendingTransition = { status, count, sinceMs };
            }
        }
        if (transitioned) {
            this.transitions.unshift({ status, at: new Date(transitionAtMs).toISOString() });
            this.transitions = this.transitions.slice(0, MAX_TRANSITIONS);
        }
        this.persist(atMs, transitioned);
    }

    snapshot(now: Date = new Date()): BackendStatusHistorySnapshot {
        this.load();
        const sums = this.windowSums(now.getTime());
        return {
            since: this.since,
            checkedAt: this.checkedAt,
            checks: this.checks,
            okChecks: this.okChecks,
            windowDays: STATUS_HISTORY_WINDOW_DAYS,
            windowChecks: sums.ok + sums.degraded + sums.provider + sums.service + sums.down,
            windowOkChecks: sums.ok,
            windowDegradedChecks: sums.degraded + sums.provider + sums.service,
            windowProviderChecks: sums.provider,
            windowServiceDegradedChecks: sums.service,
            windowUnclassifiedDegradedChecks: sums.degraded,
            windowDownChecks: sums.down,
            transitions: collapseStatusTransitions(this.transitions),
            persistent: this.persistent,
        };
    }
}

const history = new BackendStatusHistory();

export function recordBackendStatus(
    status: BackendStatusValue,
    degradedClass: 'provider' | 'service' = 'service',
): void {
    history.record(status, new Date(), degradedClass);
}

export function getBackendStatusHistory(): BackendStatusHistorySnapshot {
    return history.snapshot();
}

/** Solo para tests: cada caso parte sin historial del anterior. */
export function resetBackendStatusHistoryForTests(): void {
    const fresh = new BackendStatusHistory(null);
    Object.assign(history, fresh);
}
