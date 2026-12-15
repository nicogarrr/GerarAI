/**
 * Historial del estado público (/estado): transiciones y proporción de
 * comprobaciones operativas. Solo se anota cuando la sonda se ejecuta de
 * verdad (la caché de 5 s coalesce consultas) y la página declara la ventana
 * y el número de comprobaciones, para que el porcentaje no se lea como un SLA.
 *
 * Persistencia sin migración: si el operador define
 * GERARAI_STATUS_HISTORY_FILE apuntando a un volumen que sobreviva al
 * contenedor web, el historial se carga de ese JSON al arrancar y se guarda
 * (escritura atómica, como mucho una por minuto salvo transición) para que
 * un despliegue no reinicie la ventana a «1 comprobación». Sin esa variable
 * —o si el fichero no se puede leer/escribir— el registro vive en memoria
 * del proceso y la página lo dice tal cual (`persistent: false`).
 */

import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';

export type BackendStatusValue = 'ok' | 'degraded' | 'down';

export type StatusTransition = { status: BackendStatusValue; at: string };

export type BackendStatusHistorySnapshot = {
    /** Primera comprobación registrada (ISO) o null. */
    since: string | null;
    /** Última comprobación registrada (ISO) o null. */
    checkedAt: string | null;
    /** Comprobaciones reales de la sonda (sin contar aciertos de caché). */
    checks: number;
    /** De ellas, cuántas dijeron operativo. */
    okChecks: number;
    /** Desglose degradado/caído de las comprobaciones con desglose conocido.
     *  Opcional: historiales guardados antes del desglose no lo traen y la
     *  página no inventa el reparto. Un degradado conocido (p. ej. cuota IA)
     *  no es una caída: el porcentaje útil es «sin caída», no «operativo». */
    degradedChecks?: number;
    downChecks?: number;
    /** Comprobaciones incluidas en el desglose (<= checks). */
    splitChecks?: number;
    /** Primera comprobación incluida en el desglose (ISO) o null si el
     *  historial guardado es anterior a este campo: los porcentajes del
     *  desglose son de ESA ventana (splitChecks desde splitSince), no de
     *  checks desde since. Sin splitSince no se inventa el inicio. */
    splitSince?: string | null;
    /** Cambios de estado, del más reciente al más antiguo. */
    transitions: StatusTransition[];
    /** true solo si el registro se está guardando en disco (volumen). */
    persistent: boolean;
};

const MAX_TRANSITIONS = 20;
// Una transición exige dos sondeos seguidos Y al menos un minuto en el
// nuevo estado: con la caché de 5 s, dos sondeos pueden ser 10 s de
// parpadeo (timeout transitorio) y el historial alternaba
// degradado/caído/degradado sin que hubiera cambiado nada real.
const TRANSITION_CONFIRM_MS = 60_000;

/**
 * Transiciones para pintar: sin duplicados consecutivos del mismo
 * estado (historiales guardados por versiones anteriores los traen).
 * De cada racha se conserva la más antigua, que es desde cuándo dura
 * ese estado. No se borran estados breves distintos: las caídas cortas
 * ya cuentan en el porcentaje y ocultarlas sería maquillar.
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

export class BackendStatusHistory {
    private since: string | null = null;
    private checkedAt: string | null = null;
    private checks = 0;
    private okChecks = 0;
    private degradedChecks = 0;
    private downChecks = 0;
    private splitChecks = 0;
    private splitSince: string | null = null;
    // Histéresis de transiciones: un solo sondeo caído entre degradados
    // (timeout transitorio) hacía alternar caído/degradado en el historial.
    // La transición se anota al segundo sondeo seguido en el nuevo estado;
    // el estado actual que pinta la página sigue siendo el de la sonda.
    private pendingTransition: { status: BackendStatusValue; count: number; sinceMs: number } | null = null;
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
            if (typeof checks !== 'number' || !Number.isInteger(checks) || checks < 0) return;
            if (typeof okChecks !== 'number' || !Number.isInteger(okChecks) || okChecks < 0 || okChecks > checks) return;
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
            const split = [data.degradedChecks, data.downChecks, data.splitChecks];
            if (split.every((v) => typeof v === 'number' && Number.isInteger(v) && v >= 0)
                && (data.splitChecks as number) <= checks
                && (data.degradedChecks as number) + (data.downChecks as number) <= (data.splitChecks as number)) {
                this.degradedChecks = data.degradedChecks as number;
                this.downChecks = data.downChecks as number;
                this.splitChecks = data.splitChecks as number;
                this.splitSince = isIso(data.splitSince) ? data.splitSince : null;
            }
            this.transitions = transitions;
            this.persistent = true;
        } catch {
            // Sin fichero todavía (primer arranque) o ilegible: se parte de
            // memoria y el primer guardado dirá si el volumen es escribible.
        }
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
                degradedChecks: this.degradedChecks,
                downChecks: this.downChecks,
                splitChecks: this.splitChecks,
                splitSince: this.splitSince,
                transitions: this.transitions,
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

    record(status: BackendStatusValue, at: Date = new Date()): void {
        this.load();
        const iso = at.toISOString();
        this.since ??= iso;
        this.checkedAt = iso;
        this.checks += 1;
        if (this.splitChecks === 0) this.splitSince = iso;
        this.splitChecks += 1;
        if (status === 'ok') this.okChecks += 1;
        else if (status === 'degraded') this.degradedChecks += 1;
        else this.downChecks += 1;
        const current = this.transitions[0]?.status;
        let transitioned = false;
        if (current === status) {
            this.pendingTransition = null;
        } else if (current === undefined) {
            transitioned = true;
        } else {
            const pending = this.pendingTransition?.status === status
                ? this.pendingTransition : null;
            const count = pending ? pending.count + 1 : 1;
            const sinceMs = pending ? pending.sinceMs : at.getTime();
            if (count >= 2 && at.getTime() - sinceMs >= TRANSITION_CONFIRM_MS) {
                transitioned = true;
                this.pendingTransition = null;
            } else {
                this.pendingTransition = { status, count, sinceMs };
            }
        }
        if (transitioned) {
            this.transitions.unshift({ status, at: iso });
            this.transitions = this.transitions.slice(0, MAX_TRANSITIONS);
        }
        this.persist(at.getTime(), transitioned);
    }

    snapshot(): BackendStatusHistorySnapshot {
        this.load();
        return {
            since: this.since,
            checkedAt: this.checkedAt,
            checks: this.checks,
            okChecks: this.okChecks,
            degradedChecks: this.degradedChecks,
            downChecks: this.downChecks,
            splitChecks: this.splitChecks,
            splitSince: this.splitSince,
            transitions: collapseStatusTransitions(this.transitions),
            persistent: this.persistent,
        };
    }
}

const history = new BackendStatusHistory();

export function recordBackendStatus(status: BackendStatusValue): void {
    history.record(status);
}

export function getBackendStatusHistory(): BackendStatusHistorySnapshot {
    return history.snapshot();
}

/** Solo para tests: cada caso parte sin historial del anterior. */
export function resetBackendStatusHistoryForTests(): void {
    const fresh = new BackendStatusHistory(null);
    Object.assign(history, fresh);
}
