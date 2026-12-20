import type { Alert, AlertType } from '@/lib/actions/alerts.actions';

/** Filtro de la lista de reglas: todas, por origen, disparadas, sin disparar nunca, silenciadas o un tipo. */
export type AlertListFilter = 'actionable' | 'all' | 'mine' | 'automatic' | 'fired' | 'never_fired' | 'snoozed' | AlertListKind;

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

/** Una regla con sus copias idénticas plegadas (0 = única). Las copias
 *  viajan con la entrada: contarlas en la cabecera pero no seleccionarlas
 *  en lote dejaba la copia oculta disparando tras pausar/borrar la
 *  visible, y el contador de selección no cuadraba con el del grupo. */
export type DedupedAlert = { alert: Alert; duplicates: number; duplicateAlerts?: Alert[] };

/** Una entrada de la lista: una regla suelta o un grupo de reglas del mismo valor. */
export type AlertListEntry =
    | { kind: 'single'; key: string; alert: Alert; duplicates: number; duplicateAlerts?: Alert[] }
    | { kind: 'group'; key: string; symbol: string; alerts: DedupedAlert[] };

/** Todas las reglas reales de una entrada, copias plegadas incluidas:
 *  es la unidad que cuentan cabecera, selección en lote y página. */
export function entryRules(entry: AlertListEntry): Alert[] {
    if (entry.kind === 'single') return [entry.alert, ...(entry.duplicateAlerts ?? [])];
    return entry.alerts.flatMap((item) => [item.alert, ...(item.duplicateAlerts ?? [])]);
}

/** Reglas reales de una fila plegada (representante + copias). */
export function dedupedRules(item: DedupedAlert): Alert[] {
    return [item.alert, ...(item.duplicateAlerts ?? [])];
}

/**
 * Identidad de una regla: dos reglas con la misma son la misma alerta aunque
 * tengan distinto id. El alta bloquea duplicados (409 del motor), pero pueden
 * quedar copias heredadas de antes del bloqueo.
 */
export function normalizeSymbol(symbol: string): string {
    return symbol.trim().toUpperCase().replace(/^\$/, '');
}

// Sufijos de bolsa (espejo de alert_triage._EXCHANGE_SUFFIXES): SAN y
// SAN.MC son la misma empresa a efectos de agrupar la lista; BRK.B no
// se toca («B» no es sufijo de bolsa).
const EXCHANGE_SUFFIXES = new Set([
    'MC', 'L', 'DE', 'PA', 'AS', 'MI', 'SW', 'VI', 'BR', 'LS', 'IR',
    'HE', 'OL', 'ST', 'CO', 'TO', 'AX', 'HK', 'T', 'KS', 'SA', 'MX',
    'BA', 'SN', 'F', 'BE', 'MU', 'SG', 'DU', 'HA', 'PR', 'WA', 'AT',
]);

/** Empresa de una regla para agrupar: sin sufijo de bolsa. La identidad
 *  de dedupe sigue usando el símbolo exacto (cotizaciones distintas no
 *  se pliegan), pero la lista no abre dos grupos para la misma empresa. */
export function groupSymbol(symbol: string): string {
    const value = normalizeSymbol(symbol);
    const dot = value.lastIndexOf('.');
    return dot > 0 && EXCHANGE_SUFFIXES.has(value.slice(dot + 1))
        ? value.slice(0, dot)
        : value;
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

function normalizeText(value: string | null | undefined): string {
    return (value ?? '').trim().replace(/\s+/g, ' ').toLowerCase();
}

function normalizeInstant(value: string | null | undefined): string {
    if (!value) return '';
    const time = Date.parse(value);
    return Number.isFinite(time) ? String(time) : value.trim();
}

export function alertIdentity(alert: Alert): string {
    // Activa/silenciada, canales y origen forman parte de la identidad:
    // plegar una activa con su copia silenciada (o con otro canal) dejaba
    // la copia oculta disparando tras pausar la visible. El resto se
    // normaliza (caja/espacios en nombre y objetivo, canales repetidos
    // o en otro orden, mismo instante con otro formato): sin eso, dos
    // copias automáticas de la misma regla ocupaban dos filas entre
    // cientos de reglas y el dedupe no dedupaba.
    const value = Number(alert.condition.value);
    return [
        normalizeSymbol(alert.symbol), alert.type, alert.ruleType ?? '',
        alert.condition.operator,
        Number.isFinite(value) ? String(value) : String(alert.condition.value),
        normalizeText(alert.name), normalizeText(alert.targetDescription),
        normalizeText(alert.targetMetric),
        alert.isActive ? 'activa' : 'pausada', normalizeInstant(alert.snoozedUntil),
        [...new Set(alert.channels.map((channel) => channel.trim().toLowerCase()))].sort().join(','),
        alert.source?.trim().toLowerCase() ?? '',
    ].join('|');
}

function representativeRank(alert: Alert): number {
    // La copia que se enseña es la accionable: disparada ahora, luego la
    // disparada más reciente; una copia nunca disparada no tapa a la que
    // sí disparó solo por venir antes en la respuesta del motor.
    if (isCurrentlyTriggeredAlert(alert)) return 2;
    return hasFiredEver(alert) ? 1 : 0;
}

/**
 * Pliega las reglas idénticas conservando TODAS las copias (para lote y
 * contadores exactos) y enseñando como representante la más accionable.
 * La entrada conserva el sitio de la primera copia.
 */
export function dedupeIdenticalAlerts(alerts: Alert[]): DedupedAlert[] {
    const seen = new Map<string, DedupedAlert>();
    for (const alert of alerts) {
        const key = alertIdentity(alert);
        const existing = seen.get(key);
        if (!existing) {
            seen.set(key, { alert, duplicates: 0, duplicateAlerts: [] });
            continue;
        }
        existing.duplicates += 1;
        const better = representativeRank(alert) > representativeRank(existing.alert)
            || (representativeRank(alert) === representativeRank(existing.alert)
                && firedAt(alert) > firedAt(existing.alert));
        if (better) {
            existing.duplicateAlerts = [...(existing.duplicateAlerts ?? []), existing.alert];
            existing.alert = alert;
        } else {
            existing.duplicateAlerts = [...(existing.duplicateAlerts ?? []), alert];
        }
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
 * Prioriza lo accionable entre cientos de reglas: primero las
 * disparadas en la última evaluación, luego las disparadas alguna vez
 * (la más reciente arriba), luego las sin disparar, y las
 * pausadas/silenciadas al final aunque hayan disparado hace poco —
 * están paradas por decisión del usuario y no deben encabezar la lista
 * de trabajo. Entre las nunca disparadas las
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
    // Banda: disparada AHORA (última evaluación) primero; luego histórico
    // disparado por recencia; luego nunca disparadas (propias antes que
    // automáticas); pausadas/silenciadas al final aunque dispararan ayer
    // —una pausada encabezando la lista de trabajo es ruido accionable
    // falso entre cientos de reglas—.
    const band = (alert: Alert): number => {
        if (isSnoozed(alert) || !alert.isActive) return 6 + originRank(alert);
        if (isCurrentlyTriggeredAlert(alert)) return 0;
        if (hasFiredEver(alert)) return 1;
        return 2 + originRank(alert);
    };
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
/**
 * Regla accionable para la vista por defecto: las propias y las
 * heredadas sin origen siempre; de las automáticas (730 en vivo) solo
 * las disparadas en la última evaluación. La severidad configurada no
 * es un hecho actual: la sincronización de tesis marca «high» en cada
 * regla automática que crea, así que enseñar automática crítica/alta
 * aunque nunca hubiera disparado devolvía las cientos de reglas a la
 * vista por defecto y enterraba las propias y las disparadas. Una
 * automática que dispara sí entra, sea cual sea su severidad; el resto
 * sigue en «Automáticas»/«Todas» y su aviso, si salta, en la bandeja.
 */
export function isActionableRule(alert: Alert): boolean {
    if (alertOrigin(alert) !== 'automatic') return true;
    return isCurrentlyTriggeredAlert(alert);
}

export function filterAlerts(
    alerts: Alert[],
    filter: AlertListFilter,
    query: string,
    isSnoozed: (alert: Alert) => boolean,
): Alert[] {
    return alerts.filter((alert) => {
        if (!matchesTickerQuery(alert.symbol, query)) return false;
        if (filter === 'all') return true;
        if (filter === 'actionable') return isActionableRule(alert);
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
        const symbol = groupSymbol(item.alert.symbol);
        const list = bySymbol.get(symbol);
        if (list) list.push(item);
        else bySymbol.set(symbol, [item]);
    }
    const entries: AlertListEntry[] = [];
    const seen = new Set<string>();
    for (const item of deduped) {
        const symbol = groupSymbol(item.alert.symbol);
        if (seen.has(symbol)) continue;
        seen.add(symbol);
        const same = bySymbol.get(symbol) ?? [item];
        if (same.length >= 2) entries.push({ kind: 'group', key: `group:${symbol}`, symbol, alerts: same });
        else entries.push({
            kind: 'single', key: item.alert._id, alert: item.alert,
            duplicates: item.duplicates, duplicateAlerts: item.duplicateAlerts,
        });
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
