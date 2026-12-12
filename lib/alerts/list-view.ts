import type { Alert, AlertType } from '@/lib/actions/alerts.actions';

/** Filtro de la lista de reglas: todas, disparadas, sin disparar nunca, silenciadas o un tipo. */
export type AlertListFilter = 'all' | 'fired' | 'never_fired' | 'snoozed' | AlertType | 'thesis_invalidation';

/** Una regla con el número de copias idénticas plegadas en ella (0 = única). */
export type DedupedAlert = { alert: Alert; duplicates: number };

/** Una entrada de la lista: una regla suelta o un grupo de reglas del mismo valor. */
export type AlertListEntry =
    | { kind: 'single'; key: string; alert: Alert; duplicates: number }
    | { kind: 'group'; key: string; symbol: string; alerts: DedupedAlert[] };

/**
 * Identidad de una regla: dos reglas con la misma son la misma alerta aunque
 * tengan distinto id. El alta bloquea duplicados (409 del motor), pero pueden
 * quedar copias heredadas de antes del bloqueo.
 */
export function alertIdentity(alert: Alert): string {
    return [alert.symbol, alert.type, alert.ruleType ?? '', alert.condition.operator, String(alert.condition.value), alert.name ?? '', alert.targetDescription ?? ''].join('|');
}

/**
 * Pliega las reglas idénticas: se queda la primera (la entrada viene ordenada
 * con las disparadas primero, así la conservada es la disparada más reciente)
 * y cuenta las copias plegadas.
 */
export function dedupeIdenticalAlerts(alerts: Alert[]): DedupedAlert[] {
    const seen = new Map<string, DedupedAlert>();
    for (const alert of alerts) {
        const key = alertIdentity(alert);
        const existing = seen.get(key);
        if (existing) existing.duplicates += 1;
        else seen.set(key, { alert, duplicates: 0 });
    }
    return [...seen.values()];
}

/** Reglas totales de un grupo (con las copias plegadas): es lo que cuenta la cabecera. */
export function groupRuleCount(entry: Extract<AlertListEntry, { kind: 'group' }>): number {
    return entry.alerts.reduce((total, item) => total + 1 + item.duplicates, 0);
}

/** Una regla cuenta como disparada si el motor la ha disparado alguna vez. */
export function isFiredAlert(alert: Alert): boolean {
    return Boolean(alert.lastTriggered);
}

function firedAt(alert: Alert): number {
    const time = alert.lastTriggered ? Date.parse(alert.lastTriggered) : Number.NaN;
    return Number.isFinite(time) ? time : 0;
}

/** Disparadas primero (la más reciente arriba); el resto conserva el orden recibido. */
export function sortFiredFirst(alerts: Alert[]): Alert[] {
    return alerts
        .map((alert, index) => ({ alert, index }))
        .sort((a, b) => {
            const fa = isFiredAlert(a.alert);
            const fb = isFiredAlert(b.alert);
            if (fa !== fb) return fa ? -1 : 1;
            if (fa && fb && firedAt(a.alert) !== firedAt(b.alert)) return firedAt(b.alert) - firedAt(a.alert);
            return a.index - b.index;
        })
        .map((entry) => entry.alert);
}

/**
 * Aplica filtro y búsqueda por ticker (subcadena, sin distinguir mayúsculas).
 * `isSnoozed` lo decide quien llama porque depende del reloj.
 */
export function filterAlerts(
    alerts: Alert[],
    filter: AlertListFilter,
    query: string,
    isSnoozed: (alert: Alert) => boolean,
): Alert[] {
    const needle = query.trim().toUpperCase();
    return alerts.filter((alert) => {
        if (needle && !alert.symbol.toUpperCase().includes(needle)) return false;
        if (filter === 'all') return true;
        if (filter === 'fired') return isFiredAlert(alert);
        if (filter === 'never_fired') return !isFiredAlert(alert);
        if (filter === 'snoozed') return isSnoozed(alert);
        if (filter === 'thesis_invalidation') return alert.ruleType === 'thesis_invalidation';
        return alert.type === filter;
    });
}

/**
 * Agrupa por valor las reglas repetidas (2 o más) y pliega antes las idénticas:
 * dos reglas con la misma identidad ocupan una sola fila con su recuento.
 * La entrada ocupa el sitio de la primera regla del valor, así «disparadas
 * primero» se respeta.
 */
export function groupAlertEntries(alerts: Alert[]): AlertListEntry[] {
    const deduped = dedupeIdenticalAlerts(alerts);
    const bySymbol = new Map<string, DedupedAlert[]>();
    for (const item of deduped) {
        const list = bySymbol.get(item.alert.symbol);
        if (list) list.push(item);
        else bySymbol.set(item.alert.symbol, [item]);
    }
    const entries: AlertListEntry[] = [];
    const seen = new Set<string>();
    for (const item of deduped) {
        if (seen.has(item.alert.symbol)) continue;
        seen.add(item.alert.symbol);
        const same = bySymbol.get(item.alert.symbol) ?? [item];
        if (same.length >= 2) entries.push({ kind: 'group', key: `group:${item.alert.symbol}`, symbol: item.alert.symbol, alerts: same });
        else entries.push({ kind: 'single', key: item.alert._id, alert: item.alert, duplicates: item.duplicates });
    }
    return entries;
}

/** Tipos presentes en la lista, en orden estable, para los chips de filtro. */
export function presentAlertTypes(alerts: Alert[]): Array<AlertType | 'thesis_invalidation'> {
    const order: AlertType[] = ['price_above', 'price_below', 'price_change', 'news', 'earnings'];
    const present = new Set(alerts.filter((alert) => alert.ruleType !== 'thesis_invalidation').map((alert) => alert.type));
    const kinds: Array<AlertType | 'thesis_invalidation'> = order.filter((type) => present.has(type));
    if (alerts.some((alert) => alert.ruleType === 'thesis_invalidation')) kinds.push('thesis_invalidation');
    return kinds;
}
