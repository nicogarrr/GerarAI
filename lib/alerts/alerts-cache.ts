import type { PrivateViewScope } from '@/lib/auth/private-view-cache';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

/**
 * Copia guardada del resumen de /alerts (reglas y disparadas recientes) para cuando el motor no responde. La copia volátil va por usuario (una cuenta no
 * ve las alertas de otra en este navegador), el dato lleva su fecha
 * (fetchedAt) y una entrada corrupta o con otra forma se descarta entera:
 * sin resumen válido no hay vista guardada, solo el error honesto.
 *
 * Solo se guarda el último dato BUENO (tras una lectura correcta) y un
 * fallo nunca lo pisa: ver components/alerts/AlertsManager.tsx.
 */
export type CachedAlertsOverview = {
    alerts: Alert[];
    recent: TriggeredAlertDelivery[];
    fetchedAt: string;
};

const ALERT_OPERATORS = ['>', '<', '>=', '<=', '=='];

const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);
const isNonEmptyString = (value: unknown): value is string =>
    typeof value === 'string' && value.trim().length > 0;
const isFiniteNumber = (value: unknown): value is number =>
    typeof value === 'number' && Number.isFinite(value);
const isStringArray = (value: unknown): value is string[] =>
    Array.isArray(value) && value.every((entry) => typeof entry === 'string');
const isOptionalString = (value: unknown): value is string | null | undefined =>
    value === undefined || value === null || typeof value === 'string';

function isAlert(value: unknown): value is Alert {
    if (!isRecord(value)) return false;
    if (!isNonEmptyString(value._id) || typeof value.symbol !== 'string') return false;
    if (!isNonEmptyString(value.type)) return false;
    if (!isRecord(value.condition)) return false;
    if (typeof value.condition.operator !== 'string' || !ALERT_OPERATORS.includes(value.condition.operator)) return false;
    const conditionValue = value.condition.value;
    if (!(typeof conditionValue === 'number' ? Number.isFinite(conditionValue) : typeof conditionValue === 'string')) return false;
    if (typeof value.isActive !== 'boolean') return false;
    if (typeof value.createdAt !== 'string' || typeof value.updatedAt !== 'string') return false;
    if (!isStringArray(value.channels)) return false;
    if (!isFiniteNumber(value.triggerCount)) return false;
    if (!isOptionalString(value.lastTriggered) || !isOptionalString(value.lastEvaluatedAt)) return false;
    if (!(value.lastValue === undefined || value.lastValue === null || typeof value.lastValue === 'string')) return false;
    if (!isOptionalString(value.lastResultStatus) || !isOptionalString(value.lastCloseDate)) return false;
    if (!isOptionalString(value.lastPriceBasis) || !isOptionalString(value.lastPriceSource)) return false;
    if (!isOptionalString(value.snoozedUntil) || !isOptionalString(value.name)) return false;
    if (!(value.ruleType === undefined || typeof value.ruleType === 'string')) return false;
    if (!isOptionalString(value.targetDescription)) return false;
    return true;
}

function isTriggered(value: unknown): value is TriggeredAlertDelivery {
    if (!isRecord(value)) return false;
    if (!isFiniteNumber(value.id)) return false;
    for (const key of ['title', 'message', 'severity', 'status', 'alert_type', 'createdAt'] as const) {
        if (typeof value[key] !== 'string') return false;
    }
    if (!isStringArray(value.channels)) return false;
    if (!isRecord(value.deliveries)) return false;
    for (const delivery of Object.values(value.deliveries)) {
        if (!isRecord(delivery) || typeof delivery.status !== 'string') return false;
    }
    if (!isOptionalString(value.ticker) || !isOptionalString(value.triggeredAt)) return false;
    if (!isOptionalString(value.sourceUrl) || !isOptionalString(value.companyName)) return false;
    if (!isOptionalString(value.eventDate) || !isOptionalString(value.eventDateSource)) return false;
    if (!isOptionalString(value.eventForm) || !isOptionalString(value.eventHeadline)) return false;
    if (value.digest !== undefined && value.digest !== null) {
        if (!isRecord(value.digest) || !Array.isArray(value.digest.items)) return false;
        if (!isOptionalString(value.digest.asOf) || !isOptionalString(value.digest.coverage)) return false;
        for (const item of value.digest.items) {
            if (!isRecord(item) || typeof item.ticker !== 'string') return false;
            if (!(item.pct === null || isFiniteNumber(item.pct))) return false;
            if (!isOptionalString(item.status)) return false;
        }
    }
    return true;
}

function isCachedAlertsOverview(value: unknown): value is CachedAlertsOverview {
    if (!isRecord(value)) return false;
    if (!Array.isArray(value.alerts) || !value.alerts.every(isAlert)) return false;
    if (!Array.isArray(value.recent) || !value.recent.every(isTriggered)) return false;
    if (typeof value.fetchedAt !== 'string' || !Number.isFinite(Date.parse(value.fetchedAt))) return false;
    return true;
}

export function readCachedAlertsOverview(scope: PrivateViewScope | null, userId: string): CachedAlertsOverview | null {
    const value = scope?.read('alerts', userId);
    return isCachedAlertsOverview(value) ? value : null;
}

export function writeCachedAlertsOverview(scope: PrivateViewScope | null, userId: string, entry: CachedAlertsOverview): void {
    if (isCachedAlertsOverview(entry)) scope?.write('alerts', userId, entry);
}
