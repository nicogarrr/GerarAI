import type { Alert, AlertType } from '@/lib/actions/alerts.actions';

/** Filtro de la lista de reglas: todas, por origen, disparadas, sin disparar nunca, silenciadas o un tipo. */
export type AlertListFilter = 'all' | 'mine' | 'automatic' | 'fired' | 'never_fired' | 'snoozed' | AlertType | 'thesis_invalidation';

/**
 * Origen de una regla según metadata.source del motor. Con cientos de
 * reglas (741 en vivo) la mayoría no las creó el usuario: son de tesis
 * u otro productor automático, y sin clasificarlas la lista era ruido
 * indistinguible de las propias. «unknown» = heredada sin origen
 * guardado: no se afirma ni tuya ni automática.
 */
export type AlertOrigin = 'mine' | 'automatic' | 'unknown';

export function alertOrigin(alert: Alert): AlertOrigin {
    const source = alert.source?.trim().toLowerCase();
    if (source === 'user') return 'mine';
    if (source) return 'automatic';
    // La invalidación de tesis la sincroniza el motor aunque una fila
    // heredada no traiga source: nunca la tecleó el usuario.
    if (alert.ruleType === 'thesis_invalidation') return 'automatic';
    return 'unknown';
}

/** Conteo por origen de TODAS las reglas (sin filtrar): explica de un
 *  vistazo cuántas de las 741 son propias y cuántas automáticas. */
export function alertOriginCounts(alerts: Alert[]): Record<AlertOrigin, number> {
    const counts: Record<AlertOrigin, number> = { mine: 0, automatic: 0, unknown: 0 };
    for (const alert of alerts) counts[alertOrigin(alert)] += 1;
    return counts;
}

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
export function normalizeSymbol(symbol: string): string {
    return symbol.trim().toUpperCase();
}

export function alertIdentity(alert: Alert): string {
    return [normalizeSymbol(alert.symbol), alert.type, alert.ruleType ?? '', alert.condition.operator, String(alert.condition.value), alert.name ?? '', alert.targetDescription ?? ''].join('|');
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

/**
 * Prioriza lo accionable entre cientos de reglas: primero las no
 * silenciadas disparadas (la más reciente arriba), luego las no
 * silenciadas sin disparar, y las silenciadas al final aunque hayan
 * disparado hace poco — están pausadas por decisión del usuario y no
 * deben encabezar la lista de trabajo. Entre las nunca disparadas las
 * propias van antes que las automáticas genéricas (cientos de reglas
 * de tesis/productores enterraban las que el usuario creó a mano);
 * una automática ya disparada sigue arriba por recencia. Dentro de
 * cada banda se conserva el orden recibido.
 */
export function sortFiredFirst(
    alerts: Alert[],
    isSnoozed: (alert: Alert) => boolean = () => false,
): Alert[] {
    const originRank = (alert: Alert): number =>
        isFiredAlert(alert) ? 0 : { mine: 0, unknown: 1, automatic: 2 }[alertOrigin(alert)];
    const band = (alert: Alert): number =>
        (isSnoozed(alert) ? 6 : 0) + (isFiredAlert(alert) ? 0 : 3) + originRank(alert);
    return alerts
        .map((alert, index) => ({ alert, index }))
        .sort((a, b) => {
            const byBand = band(a.alert) - band(b.alert);
            if (byBand !== 0) return byBand;
            if (isFiredAlert(a.alert) && firedAt(a.alert) !== firedAt(b.alert)) {
                return firedAt(b.alert) - firedAt(a.alert);
            }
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
        if (needle && !normalizeSymbol(alert.symbol).includes(needle)) return false;
        if (filter === 'all') return true;
        if (filter === 'mine' || filter === 'automatic') return alertOrigin(alert) === filter;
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
        const symbol = normalizeSymbol(item.alert.symbol);
        const list = bySymbol.get(symbol);
        if (list) list.push(item);
        else bySymbol.set(symbol, [item]);
    }
    const entries: AlertListEntry[] = [];
    const seen = new Set<string>();
    for (const item of deduped) {
        const symbol = normalizeSymbol(item.alert.symbol);
        if (seen.has(symbol)) continue;
        seen.add(symbol);
        const same = bySymbol.get(symbol) ?? [item];
        if (same.length >= 2) entries.push({ kind: 'group', key: `group:${symbol}`, symbol, alerts: same });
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

/** Desglose legible de un grupo de reglas por tipo (con copias plegadas):
 *  la cabecera dice «Precio por encima ×3 · Nueva noticia ×2» en vez de
 *  obligar a abrir el grupo para saber qué contiene. */
export function groupTypeCounts(
    entry: Extract<AlertListEntry, { kind: 'group' }>,
): Array<{ kind: AlertType | 'thesis_invalidation'; count: number }> {
    const counts = new Map<AlertType | 'thesis_invalidation', number>();
    for (const { alert, duplicates } of entry.alerts) {
        const kind = alert.ruleType === 'thesis_invalidation' ? 'thesis_invalidation' : alert.type;
        counts.set(kind, (counts.get(kind) ?? 0) + 1 + duplicates);
    }
    const order: Array<AlertType | 'thesis_invalidation'> = [
        'price_above', 'price_below', 'price_change', 'news', 'earnings', 'thesis_invalidation',
    ];
    return order
        .filter((kind) => counts.has(kind))
        .map((kind) => ({ kind, count: counts.get(kind) ?? 0 }));
}
