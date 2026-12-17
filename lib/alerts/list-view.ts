import type { Alert, AlertType } from '@/lib/actions/alerts.actions';

/** Filtro de la lista de reglas: todas, por origen, disparadas, sin disparar nunca, silenciadas o un tipo. */
export type AlertListFilter = 'all' | 'mine' | 'automatic' | 'fired' | 'never_fired' | 'snoozed' | AlertListKind;

const SIMPLE_TYPES: readonly AlertType[] = ['price_above', 'price_below', 'price_change', 'news', 'earnings'];
const LIST_KINDS = [...SIMPLE_TYPES, 'thesis_invalidation', 'ma_cross', 'combined'] as const;
export type AlertListKind = typeof LIST_KINDS[number];

/** El editor simple no sabe conservar una especificación compuesta ni una
 * condición sincronizada por el motor. Los orígenes legacy sin marca sí
 * siguen siendo editables si el tipo guardado coincide con el formulario. */
export function canEditAlert(alert: Alert): boolean {
    return alertOrigin(alert) !== 'automatic'
        && SIMPLE_TYPES.includes(alert.type)
        && (alert.ruleType == null || alert.ruleType === alert.type);
}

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

/**
 * ¿Coincide un ticker con la búsqueda compartida de /alerts? Subcadena
 * sin distinguir mayúsculas, el mismo criterio en reglas y en la
 * bandeja de disparadas: dos criterios distintos hacían que buscar
 * «NVDA» filtrara las reglas y dejara la bandeja superior intacta.
 * Sin búsqueda coincide todo; un aviso sin ticker (resumen, cartera)
 * no coincide con ninguna búsqueda por ticker.
 */
export function matchesTickerQuery(ticker: string | null | undefined, query: string): boolean {
    const needle = query.trim().toUpperCase();
    if (!needle) return true;
    return ticker != null && normalizeSymbol(ticker).includes(needle);
}

export function alertIdentity(alert: Alert): string {
    // Activa/silenciada, canales y origen forman parte de la identidad:
    // plegar una activa con su copia silenciada (o con otro canal) dejaba
    // la copia oculta disparando tras pausar la visible.
    return [
        normalizeSymbol(alert.symbol), alert.type, alert.ruleType ?? '',
        alert.condition.operator, String(alert.condition.value),
        alert.name ?? '', alert.targetDescription ?? '', alert.targetMetric ?? '',
        alert.isActive ? 'activa' : 'pausada', alert.snoozedUntil ?? '',
        [...alert.channels].sort().join(','), alert.source?.trim().toLowerCase() ?? '',
    ].join('|');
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

/**
 * Histórico: el motor ha disparado la regla alguna vez. Es lo que cuentan
 * el contador de la cabecera, el filtro «han disparado alguna vez» (cuyo
 * complemento es «sin disparar nunca») y el orden por recencia. NO es el
 * estado actual: una regla que disparó hace meses y hoy está lejos del
 * umbral seguía etiquetada «Disparada» como si lo estuviera ahora.
 */
export function hasFiredEver(alert: Alert): boolean {
    return Boolean(alert.lastTriggered);
}

/** Alias histórico de hasFiredEver; no usar para el estado actual. */
export const isFiredAlert = hasFiredEver;

/**
 * Estado actual según la última evaluación del motor: disparó en esa
 * pasada (`last_result.status === 'triggered'`, es decir, la condición se
 * cumplió y no estaba en cooldown) y la regla sigue activa. Sin esa
 * marca no se afirma que esté disparada ahora aunque disparara antes.
 */
export function isCurrentlyTriggeredAlert(alert: Alert): boolean {
    return alert.isActive && alert.lastResultStatus === 'triggered';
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
        hasFiredEver(alert) ? 0 : { mine: 0, unknown: 1, automatic: 2 }[alertOrigin(alert)];
    const band = (alert: Alert): number =>
        (isSnoozed(alert) ? 6 : 0) + (hasFiredEver(alert) ? 0 : 3) + originRank(alert);
    return alerts
        .map((alert, index) => ({ alert, index }))
        .sort((a, b) => {
            const byBand = band(a.alert) - band(b.alert);
            if (byBand !== 0) return byBand;
            if (hasFiredEver(a.alert) && firedAt(a.alert) !== firedAt(b.alert)) {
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
    return alerts.filter((alert) => {
        if (!matchesTickerQuery(alert.symbol, query)) return false;
        if (filter === 'all') return true;
        if (filter === 'mine' || filter === 'automatic') return alertOrigin(alert) === filter;
        if (filter === 'fired') return hasFiredEver(alert);
        if (filter === 'never_fired') return !hasFiredEver(alert);
        if (filter === 'snoozed') return isSnoozed(alert);
        return (alert.ruleType ?? alert.type) === filter;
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
export function presentAlertTypes(alerts: Alert[]): AlertListKind[] {
    const present = new Set(alerts.map((alert) => alert.ruleType ?? alert.type));
    return LIST_KINDS.filter((type) => present.has(type));
}

/** Desglose legible de un grupo de reglas por tipo (con copias plegadas):
 *  la cabecera dice «Precio por encima ×3 · Nueva noticia ×2» en vez de
 *  obligar a abrir el grupo para saber qué contiene. */
export function groupTypeCounts(
    entry: Extract<AlertListEntry, { kind: 'group' }>,
): Array<{ kind: AlertListKind; count: number }> {
    const counts = new Map<string, number>();
    for (const { alert, duplicates } of entry.alerts) {
        const kind = alert.ruleType ?? alert.type;
        counts.set(kind, (counts.get(kind) ?? 0) + 1 + duplicates);
    }
    return LIST_KINDS
        .filter((kind) => counts.has(kind))
        .map((kind) => ({ kind, count: counts.get(kind) ?? 0 }));
}
