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
    /** Cambios de estado, del más reciente al más antiguo. */
    transitions: StatusTransition[];
    /** true solo si el registro se está guardando en disco (volumen). */
    persistent: boolean;
};

const MAX_TRANSITIONS = 20;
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
        if (status === 'ok') this.okChecks += 1;
        const transitioned = this.transitions[0]?.status !== status;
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
            transitions: [...this.transitions],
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
