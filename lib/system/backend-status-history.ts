/**
 * Historial en memoria del estado público (/estado): transiciones y
 * proporción de comprobaciones operativas desde que arrancó este proceso
 * web. No es un registro de disponibilidad a largo plazo: se reinicia con
 * cada despliegue y solo se anota cuando la sonda se ejecuta de verdad
 * (la caché de 5 s coalesce consultas). La página lo declara tal cual, con
 * la ventana y el número de comprobaciones, para que el porcentaje no se
 * lea como un SLA.
 */

export type BackendStatusValue = 'ok' | 'degraded' | 'down';

export type StatusTransition = { status: BackendStatusValue; at: string };

export type BackendStatusHistorySnapshot = {
    /** Primera comprobación registrada en este proceso (ISO) o null. */
    since: string | null;
    /** Última comprobación registrada (ISO) o null. */
    checkedAt: string | null;
    /** Comprobaciones reales de la sonda (sin contar aciertos de caché). */
    checks: number;
    /** De ellas, cuántas dijeron operativo. */
    okChecks: number;
    /** Cambios de estado, del más reciente al más antiguo. */
    transitions: StatusTransition[];
};

const MAX_TRANSITIONS = 20;

export class BackendStatusHistory {
    private since: string | null = null;
    private checkedAt: string | null = null;
    private checks = 0;
    private okChecks = 0;
    private transitions: StatusTransition[] = [];

    record(status: BackendStatusValue, at: Date = new Date()): void {
        const iso = at.toISOString();
        this.since ??= iso;
        this.checkedAt = iso;
        this.checks += 1;
        if (status === 'ok') this.okChecks += 1;
        if (this.transitions[0]?.status !== status) {
            this.transitions.unshift({ status, at: iso });
            this.transitions = this.transitions.slice(0, MAX_TRANSITIONS);
        }
    }

    snapshot(): BackendStatusHistorySnapshot {
        return {
            since: this.since,
            checkedAt: this.checkedAt,
            checks: this.checks,
            okChecks: this.okChecks,
            transitions: [...this.transitions],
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
    const fresh = new BackendStatusHistory();
    Object.assign(history, fresh);
}
