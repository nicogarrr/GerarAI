'use server';

import { jsonBody, researchRequest } from '@/lib/research/client';
import { HOME_ALERT_AUXILIARY_MS } from '@/lib/home/read-section';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import { requestCache } from '@/lib/cache/requestCache';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { AppError, isNextRedirectError, ValidationError } from '@/lib/types/errors';
import { paginateAll } from '@/lib/paginate-all';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import type { components } from '@/lib/research/openapi.generated';
import { parseDailyDigest, type DailyDigestData } from '@/lib/alerts/daily-digest';
import { actionableCount } from '@/lib/alerts/badge';
import { INBOX_PAGE_SIZE, parseInboxPage, type AlertInbox } from '@/lib/alerts/inbox';
import { ALERT_SEVERITIES, normalizeAlertSeverity, type AlertSeverity } from '@/lib/alerts/severity';

export type AlertType = 'price_above' | 'price_below' | 'price_change' | 'news' | 'earnings';

export type { AlertSeverity } from '@/lib/alerts/severity';

export interface Alert {
    _id: string;
    symbol: string;
    type: AlertType;
    condition: {
        operator: '>' | '<' | '>=' | '<=' | '==';
        value: number | string;
    };
    isActive: boolean;
    lastTriggered?: string;
    createdAt: string;
    updatedAt: string;
    /** Estado de evaluacion del motor (job alert_rule_evaluation, cada 5 min). */
    channels: string[];
    triggerCount: number;
    lastEvaluatedAt?: string;
    lastValue?: string | null;
    lastResultStatus?: string;
    /** Fecha del cierre comparado en la ultima evaluacion (YYYY-MM-DD); null si no consta. */
    lastCloseDate?: string | null;
    /** Serie del precio evaluado: 'official_close' (barra diaria canónica,
     *  la misma que el cierre datado de la ficha) o 'spot_quote' (foto del
     *  proveedor, no cierre oficial); null en evaluaciones antiguas. */
    lastPriceBasis?: string | null;
    /** Fuente guardada de esa fila (yfinance, FMP, Finnhub…); null si no consta. */
    lastPriceSource?: string | null;
    /** Fin del silencio en ISO; null o ausente = la regla no esta silenciada. */
    snoozedUntil?: string | null;
    /** Nombre guardado de la regla (en las de tesis dice qué vigila). */
    name?: string | null;
    /** Tipo real de la regla tal como lo guarda el motor (puede ser distinto de AlertType). */
    ruleType?: string;
    /** Descripción del criterio en reglas derivadas de una tesis. */
    targetDescription?: string | null;
    /** Métrica del criterio en reglas derivadas de una tesis («precio»,
     *  «margen_seguridad_pct», «metrica:roic»…): decide con cuántos
     *  decimales se muestra el umbral en /alerts. */
    targetMetric?: string | null;
    /** Origen guardado por el motor (metadata.source): «user» si la creó
     *  el usuario, «thesis» si la sincronizó una tesis, otro valor si la
     *  generó el sistema; null en reglas heredadas sin origen. Sin este
     *  dato la lista mezclaba cientos de reglas automáticas con las
     *  propias y no había forma de filtrar el ruido. */
    source?: string | null;
    /** Prioridad guardada de la regla (la que hereda cada disparo).
     *  Ausente solo en copias/fixture anteriores a exponerla: el
     *  formulario de edición cae entonces al defecto «medium». */
    severity?: AlertSeverity;
}

export interface CreateAlertInput {
    symbol: string;
    type: AlertType;
    condition: Alert['condition'];
    /** Prioridad elegida; ausente = «medium» (atajos sin selector). */
    severity?: AlertSeverity;
}

type ResearchAlertRule = {
    id: number;
    active: boolean;
    name?: string | null;
    rule_type: Alert['type'];
    severity?: string | null;
    target?: { description?: string | null; metric?: string | null } | null;
    condition: Alert['condition'];
    channels: string[];
    trigger_count: number;
    last_evaluated_at?: string | null;
    last_value?: string | null;
    last_result?: {
        status?: string;
        observation?: {
            date?: string | null;
            latest_date?: string | null;
            basis?: string | null;
            series_basis?: string | null;
            source?: string | null;
            sources?: Array<string | null> | null;
        } | null;
    } | null;
    last_triggered_at?: string | null;
    created_at: string;
    updated_at: string;
    metadata: {
        ticker?: string;
        snoozed_until?: string | null;
        source?: string | null;
    };
};

function toAlert(alert: ResearchAlertRule): Alert {
    return {
        _id: String(alert.id),
        symbol: alert.metadata.ticker ?? '',
        type: alert.rule_type,
        condition: alert.condition,
        isActive: alert.active,
        lastTriggered: alert.last_triggered_at ?? undefined,
        createdAt: alert.created_at,
        updatedAt: alert.updated_at,
        channels: alert.channels ?? ['in_app'],
        triggerCount: alert.trigger_count ?? 0,
        lastEvaluatedAt: alert.last_evaluated_at ?? undefined,
        lastValue: alert.last_value ?? null,
        lastResultStatus: alert.last_result?.status,
        // Fecha del cierre que se comparo en la ultima pasada; sin ella la
        // vista no puede fechar el precio ni decir con que se evaluara.
        lastCloseDate:
            alert.last_result?.observation?.date ??
            alert.last_result?.observation?.latest_date ??
            null,
        // En price_change `basis` es adj_close/close; la serie (oficial o
        // spot) viaja en series_basis. En precio, basis ya es la serie.
        lastPriceBasis:
            alert.last_result?.observation?.series_basis ??
            (alert.last_result?.observation?.basis === 'official_close' ||
            alert.last_result?.observation?.basis === 'spot_quote'
                ? alert.last_result.observation.basis
                : null),
        lastPriceSource:
            alert.last_result?.observation?.source ??
            alert.last_result?.observation?.sources?.[0] ??
            null,
        snoozedUntil: alert.metadata.snoozed_until ?? null,
        name: alert.name ?? null,
        ruleType: alert.rule_type,
        targetDescription: alert.target?.description ?? null,
        targetMetric: alert.target?.metric ?? null,
        source: typeof alert.metadata?.source === 'string' && alert.metadata.source.trim()
            ? alert.metadata.source.trim()
            : null,
        // La API ya devolvía severity en AlertRuleOut y aquí se
        // descartaba: la lista/edición no podían enseñar ni conservar
        // la prioridad guardada.
        severity: normalizeAlertSeverity(alert.severity),
    };
}

/**
 * Valida lo que el alta y la edicion comparten, en el servidor: una regla
 * editada no puede quedar con un simbolo o un umbral que el motor no sepa
 * comparar, igual que no puede nacer asi.
 */
function validateAlertInput(input: CreateAlertInput): void {
    if (input.severity !== undefined && !ALERT_SEVERITIES.includes(input.severity)) {
        throw new ValidationError('Prioridad de alerta no válida', 'severity');
    }
    const symbol = input.symbol.trim().toUpperCase();
    if (!/^[A-Z0-9.\-]{1,20}$/.test(symbol)) {
        throw new ValidationError('Introduce un ticker válido', 'symbol');
    }
    if (input.type === 'price_above' || input.type === 'price_below') {
        const threshold = Number(input.condition.value);
        // Un umbral de precio <= 0 nunca es una regla util y antes se guardaba tal cual (p. ej. -5).
        if (!Number.isFinite(threshold) || threshold <= 0) {
            throw new ValidationError('El precio debe ser mayor que 0', 'value');
        }
    }
}

export async function createAlert(input: CreateAlertInput): Promise<Alert> {
    const symbol = input.symbol.trim().toUpperCase();
    validateAlertInput(input);
    await researchRequest('/api/companies/ensure', {
        method: 'POST',
        body: jsonBody({ ticker: symbol }),
    });
    const alert = await researchRequest<ResearchAlertRule>('/api/alerts', {
        method: 'POST',
        body: jsonBody({
            ticker: symbol,
            alert_type: input.type,
            operator: input.condition.operator,
            value: input.condition.value,
            severity: normalizeAlertSeverity(input.severity),
        }),
    });
    await invalidateAlertCaches();
    return toAlert(alert);
}

/** PATCH de la regla con los campos dados. Comparte cache e invalidacion. */
async function patchAlert(alertId: string, body: Record<string, unknown>): Promise<Alert> {
    if (!/^\d+$/.test(alertId)) throw new ValidationError('Alerta no válida', 'alertId');
    const alert = await researchRequest<ResearchAlertRule>(`/api/alerts/rules/${alertId}`, {
        method: 'PATCH',
        body: jsonBody(body),
    });
    await invalidateAlertCaches();
    return toAlert(alert);
}

/** Edita los campos del formulario de alta (tipo, umbral y, opcional, ticker). */
export async function updateAlert(alertId: string, input: CreateAlertInput): Promise<Alert> {
    validateAlertInput(input);
    return patchAlert(alertId, {
        ticker: input.symbol.trim().toUpperCase(),
        alert_type: input.type,
        operator: input.condition.operator,
        value: input.condition.value,
        // Sin severidad en la entrada se conserva la guardada: editar
        // el umbral desde un atajo no debe resetear la prioridad.
        ...(input.severity ? { severity: input.severity } : {}),
    });
}

/**
 * Silencia la regla hasta ``until`` (ISO) o la reactiva con ``null``.
 *
 * El modelo no tiene columna de silencio: el backend guarda la fecha en
 * metadata y el motor deja de evaluar hasta que caduca.
 */
export async function setAlertSnooze(alertId: string, until: string | null): Promise<Alert> {
    return patchAlert(alertId, { snoozed_until: until });
}

export type CreateAlertResult =
    | { ok: true; alert: Alert }
    | { ok: false; cause: 'validation' | 'duplicate'; message: string };

/**
 * Alta de alerta con los rechazos de negocio como RESULTADO, no como throw.
 *
 * Bug (suite E2E de flujos, 28-oct-2026): un símbolo con formato válido pero
 * inexistente (ZZZQX) llega al backend, que responde 422 «Símbolo no
 * reconocido: ZZZQX. Comprueba que exista en bolsa.». Lanzado desde la server
 * action salía como POST /alerts 500 y, en producción, Next enmascara el
 * mensaje («An error occurred in the Server Components render…»): el
 * cliente lo clasificaba como motor caído y pedía «reintenta en unos
 * segundos» para un símbolo que nunca va a existir. Un 4xx de negocio viaja
 * ahora como dato serializable con su mensaje en español; lo demás (motor
 * caído, sesión) sigue lanzando.
 */
export async function createAlertResult(input: CreateAlertInput): Promise<CreateAlertResult> {
    try {
        return { ok: true, alert: await createAlert(input) };
    } catch (error) {
        if (isNextRedirectError(error)) throw error;
        if (error instanceof AppError) {
            if (error.code === 'VALIDATION_ERROR') {
                return { ok: false, cause: 'validation', message: await backendMessageForRequest(error.message) };
            }
            if (error.code === 'RESEARCH_API_ERROR' && error.statusCode === 409) {
                return { ok: false, cause: 'duplicate', message: await backendMessageForRequest('Ya tienes esta alerta configurada.') };
            }
            if (error.code === 'RESEARCH_API_ERROR' && [400, 404, 422].includes(error.statusCode)) {
                const message = error.statusCode === 404
                    ? `Símbolo no reconocido: ${input.symbol.trim().toUpperCase()}. Comprueba que exista en bolsa.`
                    : error.message;
                return { ok: false, cause: 'validation', message: await backendMessageForRequest(message) };
            }
        }
        throw error;
    }
}

/** Condición de una alerta compuesta (cruce de medias o combinada). */
export type CompoundCondition =
    | { kind: 'price_above' | 'price_below'; value: number }
    | { kind: 'price_change'; operator: '>' | '<' | '>=' | '<='; value: number }
    | { kind: 'ma_cross'; fast: number; slow: number; direction: 'up' | 'down' }
    | { kind: 'combined'; logic: 'all' | 'any'; conditions: CompoundCondition[] };

/**
 * Alta de alerta por cruce de medias o combinada (encendida por defecto
 * en el servidor); el backend responde 404 con el flag apagado y valida
 * la condición completa (periodos, rangos y
 * número de subcondiciones) antes de guardarla.
 */
export async function createCompoundAlertResult(input: {
    symbol: string;
    spec: CompoundCondition;
    severity?: AlertSeverity;
}): Promise<CreateAlertResult> {
    const symbol = input.symbol.trim().toUpperCase();
    if (!/^[A-Z0-9.\-]{1,20}$/.test(symbol)) {
        return { ok: false, cause: 'validation', message: 'Introduce un ticker válido' };
    }
    try {
        await researchRequest('/api/companies/ensure', {
            method: 'POST',
            body: jsonBody({ ticker: symbol }),
        });
        const alert = await researchRequest<ResearchAlertRule>('/api/alerts', {
            method: 'POST',
            body: jsonBody({
                ticker: symbol,
                alert_type: input.spec.kind,
                operator: '==',
                value: 1,
                spec: input.spec,
                severity: normalizeAlertSeverity(input.severity),
            }),
        });
        await invalidateAlertCaches();
        return { ok: true, alert: toAlert(alert) };
    } catch (error) {
        if (isNextRedirectError(error)) throw error;
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR'
            && [400, 404, 422].includes(error.statusCode)) {
            return {
                ok: false,
                cause: 'validation',
                message: await backendMessageForRequest(error.message),
            };
        }
        throw error;
    }
}

/**
 * Claves de caché con alcance de usuario: la caché vive en memoria del
 * servidor Next, así que una clave global ("alerts:user:active") podría
 * devolver las alertas de OTRO usuario en el mismo proceso.
 */
async function alertCacheKeys(): Promise<{ user: string; active: string; recent: (limit: number) => string }> {
    const { id } = await requireAuthenticatedUser();
    return {
        user: id,
        active: `alerts:user:${id}:active`,
        recent: (limit: number) => `alerts:user:${id}:recent:${limit}`,
    };
}

/** Toda mutacion de reglas invalida el listado y el historial reciente. */
async function invalidateAlertCaches(): Promise<void> {
    const keys = await alertCacheKeys();
    // Todo lo del usuario cae junto: reglas, muestra, páginas de bandeja
    // y campana. Invalidar solo reglas/muestra dejaba la bandeja y el
    // badge con el total anterior a la acción hasta caducar su TTL.
    requestCache.invalidatePrefix(`alerts:user:${keys.user}:`);
}

// User alerts are a short-lived read: mutations explicitly invalidate the keys.
// El endpoint pagina con limit/offset (defecto 100, max 500): sin paginar, un
// usuario con mas de 100 reglas activas veria una lista CORTADA como completa.
// paginateAll pide todas las paginas y lanza si el backend no avanza: nunca se
// entrega una parcial.
const ALERT_RULES_PAGE = 500;
export async function getUserAlerts(): Promise<Alert[]> {
    const keys = await alertCacheKeys();
    const alerts = await cachedFetch(
        keys.active,
        () =>
            paginateAll(
                (offset) =>
                    researchRequest<ResearchAlertRule[]>(
                        `/api/alerts/rules?active=true&limit=${ALERT_RULES_PAGE}&offset=${offset}`,
                    ),
                ALERT_RULES_PAGE,
                (rule) => String(rule.id),
            ),
        15,
    );
    return alerts.map(toAlert);
}

export type AlertsLoadCause = 'session' | 'forbidden' | 'rate' | 'offline' | 'unknown';
export type UserAlertsResult =
    | { ok: true; alerts: Alert[] }
    | { ok: false; cause: AlertsLoadCause };

/**
 * Variante con causa explícita para la vista: el AppError pierde su
 * statusCode al cruzar la frontera de la server action, así que la causa se
 * resuelve aquí, en servidor, donde el código de estado es real. Nunca se
 * inventa: solo una sesión local ausente/expirada (AuthenticationError,
 * code AUTH_ERROR, lanzada antes de llamar al backend) prueba 'session' y
 * justifica el enlace de re-login. Un 401 del backend (RESEARCH_API_ERROR)
 * NO prueba sesión caducada — también lo produce una firma de servidor
 * errónea — así que queda 'unknown' con mensaje neutro: nunca se induce al
 * usuario a re-entrar por un fallo del servidor. 403 -> forbidden (permiso
 * denegado, sin re-login), 429 -> rate, AppError 5xx / fallo de red ->
 * offline, cualquier otra cosa -> unknown.
 */
export async function getUserAlertsResult(): Promise<UserAlertsResult> {
    try {
        return { ok: true, alerts: await getUserAlerts() };
    } catch (error) {
        if (isNextRedirectError(error)) throw error;
        let cause: AlertsLoadCause = 'unknown';
        if (error instanceof AppError) {
            if (error.code === 'AUTH_ERROR') cause = 'session';
            else if (error.statusCode === 403) cause = 'forbidden';
            else if (error.statusCode === 429) cause = 'rate';
            else if (error.statusCode >= 500) cause = 'offline';
        } else if (error instanceof Error && /fetch|network|econn|timeout|abort/i.test(error.message)) {
            cause = 'offline';
        }
        return { ok: false, cause };
    }
}

export async function deleteAlert(alertId: string): Promise<void> {
    if (!/^\d+$/.test(alertId)) throw new ValidationError('Alerta no válida', 'alertId');
    await researchRequest(`/api/alerts/rules/${alertId}`, {
        method: 'DELETE',
    });
    await invalidateAlertCaches();
}

export interface TriggeredAlertDelivery {
    id: number;
    companyId?: number | null;
    originalSeverity?: 'critical' | 'high';
    title: string;
    message: string;
    severity: string;
    status: string;
    alert_type: string;
    channels: string[];
    deliveries: Record<string, { status: string; attempted_at?: string; error?: string | null }>;
    ticker: string | null;
    /** Hora del ultimo disparo real; null en filas anteriores a la migracion 0036 (se desconoce). */
    triggeredAt: string | null;
    /** URL del documento fuente (filing/noticia/Form 4) cuando el backend la conoce; null si no consta. */
    sourceUrl: string | null;
    companyName: string | null;
    eventDate: string | null;
    eventDateSource: string | null;
    eventForm: string | null;
    /** Titular de la noticia de origen; null si no consta. */
    eventHeadline?: string | null;
    /** Nombre de la fuente declarado por el backend; null si no consta. */
    sourceName?: string | null;
    publicSourceHeadline?: string | null;
    watchReading?: { status: 'unverified' | 'unchanged'; label: string };
    /** Dirección del hecho (positive/negative/neutral/mixed); null si no consta. */
    impactDirection?: string | null;
    /** Resumen diario con datos reales (solo alert_type=daily_digest); null en filas antiguas sin digest_items. */
    digest?: DailyDigestData | null;
    /** Rareza del movimiento del día frente a su histórico (P9); null si no
     *  se puntuó o fue normal: lo normal no se pinta, sería ruido. */
    anomaly?: { severity: 'destacado' | 'extremo'; todayPct: number; percentileAbs: number; sessions: number } | null;
    createdAt: string;
    /** Copias del mismo hecho plegadas en este representante (triaje backend). */
    groupedCount?: number;
    /** Ruido informativo caducado: fuera del conteo abierto (historial). */
    staleNoise?: boolean;
    /** Peso (%) en tus posiciones; ausente si el valor no está en cartera. */
    portfolioWeightPct?: number;
}

type ResearchAlertRow = {
    id: number;
    company_id?: number | null;
    title: string;
    message: string;
    severity: string;
    status: string;
    alert_type: string;
    channels: string[];
    metadata: {
        deliveries?: TriggeredAlertDelivery['deliveries'];
        watch_reading?: unknown;
        watch_label?: unknown;
        digest_items?: unknown;
        anomaly?: unknown;
        grouped_count?: unknown;
        stale_noise?: unknown;
        portfolio_weight_pct?: unknown;
        severity_original?: unknown;
        impact_direction?: unknown;
        source_name?: unknown;
        as_of?: unknown;
        digest_date?: unknown;
        coverage?: unknown;
    } | null;
    ticker: string | null;
    last_triggered_at: string | null;
    source_url: string | null;
    company_name?: string | null;
    event_date?: string | null;
    event_date_source?: string | null;
    event_form?: string | null;
    event_headline?: string | null;
    public_source_headline?: string | null;
    created_at: string;
};

function parseAnomaly(value: unknown): TriggeredAlertDelivery['anomaly'] {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const a = value as Record<string, unknown>;
    if (a.available !== true || (a.severity !== 'destacado' && a.severity !== 'extremo')) return null;
    const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
    const todayPct = num(a.today_pct);
    const percentileAbs = num(a.percentile_abs);
    const sessions = num(a.sessions);
    if (todayPct === null || percentileAbs === null || sessions === null) return null;
    return { severity: a.severity, todayPct, percentileAbs, sessions };
}

function toTriggeredAlert(row: ResearchAlertRow): TriggeredAlertDelivery {
    const original = row.metadata?.severity_original;
    const reading = row.metadata?.watch_reading;
    return {
        id: row.id,
        companyId: row.company_id ?? null,
        originalSeverity: original === 'critical' || original === 'high' ? original : undefined,
        title: row.title,
        message: row.message,
        severity: row.severity,
        status: row.status,
        alert_type: row.alert_type,
        channels: row.channels ?? [],
        deliveries: row.metadata?.deliveries ?? {},
        ticker: row.ticker ?? null,
        // Sin fallback silencioso: en filas antiguas se desconoce la hora del
        // ultimo disparo y la UI etiqueta created_at como «Creada», no como disparo.
        triggeredAt: row.last_triggered_at ?? null,
        sourceUrl: row.source_url ?? null,
        companyName: row.company_name ?? null,
        eventDate: row.event_date ?? null,
        eventDateSource: row.event_date_source ?? null,
        eventForm: row.event_form ?? null,
        eventHeadline: row.event_headline ?? null,
        sourceName: typeof row.metadata?.source_name === 'string' && row.metadata.source_name.trim()
            ? row.metadata.source_name.trim()
            : null,
        publicSourceHeadline: row.public_source_headline ?? null,
        watchReading: row.alert_type === 'thesis_watch' && (reading === 'unverified' || reading === 'unchanged')
            ? { status: reading, label: typeof row.metadata?.watch_label === 'string' ? row.metadata.watch_label.trim() : '' }
            : undefined,
        impactDirection: typeof row.metadata?.impact_direction === 'string'
            && row.metadata.impact_direction.trim()
            ? row.metadata.impact_direction.trim()
            : null,
        digest: row.alert_type === 'daily_digest' ? parseDailyDigest(row.metadata) : null,
        anomaly: parseAnomaly(row.metadata?.anomaly),
        groupedCount: typeof row.metadata?.grouped_count === 'number' && row.metadata.grouped_count > 0 ? row.metadata.grouped_count : undefined,
        staleNoise: row.metadata?.stale_noise === true ? true : undefined,
        portfolioWeightPct: typeof row.metadata?.portfolio_weight_pct === 'number'
            && Number.isFinite(row.metadata.portfolio_weight_pct) && row.metadata.portfolio_weight_pct > 0
            ? row.metadata.portfolio_weight_pct : undefined,
        createdAt: row.created_at,
    };
}

/** GET /api/alerts — ultimas alertas disparadas con su estado de entrega por canal. */
export async function getRecentTriggeredAlerts(limit = 20): Promise<TriggeredAlertDelivery[]> {
    const keys = await alertCacheKeys();
    const rows = await cachedFetch(keys.recent(limit), () => researchRequest<ResearchAlertRow[]>(`/api/alerts?limit=${limit}`), 15);
    return (rows ?? []).map(toTriggeredAlert);
}

/** Página fresca: totales y filas provienen de la misma proyección, sin cachés independientes. */
export async function getAlertInbox(offset = 0, priorityOnly = true, search = ''): Promise<AlertInbox> {
    const keys = await alertCacheKeys();
    const needle = typeof search === 'string' ? search.trim().toUpperCase() : '';
    if (!Number.isSafeInteger(offset) || offset < 0 || typeof priorityOnly !== 'boolean'
        || typeof search !== 'string' || needle.length > 20) {
        throw new ValidationError('Página de alertas no válida', 'offset');
    }
    // La proyección exacta tria todas las abiertas (534 hechos con 741
    // reglas): sin single-flight, cada foco/minuto/reintento lanzaba otra
    // proyección completa contra el motor y la bandeja quedaba en
    // «Calculando el total…» compitiendo consigo misma. Caché corta por
    // usuario y página (15 s, como reglas y muestra), invalidada entera
    // al actuar sobre una alerta o una regla; el fallback de motor
    // anterior (page null) no se cachea.
    return cachedFetch(
        `alerts:user:${keys.user}:inbox:${offset}:${priorityOnly}:${needle}`,
        () => fetchAlertInboxPage(offset, priorityOnly, needle),
        15,
        { validate: (data) => data.page !== null },
    );
}

async function fetchAlertInboxPage(offset: number, priorityOnly: boolean, needle = ''): Promise<AlertInbox> {
    const query = `limit=${INBOX_PAGE_SIZE}&offset=${offset}&priority_only=${priorityOnly}`
        + (needle ? `&q=${encodeURIComponent(needle)}` : '');
    try {
        const response = await researchRequest<{ items: ResearchAlertRow[] }>(`/api/alerts/inbox?${query}`);
        const recent = response.items.map(toTriggeredAlert);
        const page = parseInboxPage(response, recent.length);
        const isPriority = (item: TriggeredAlertDelivery) =>
            item.status === 'open' && ['critical', 'high'].includes(item.severity);
        // La página debe declarar la búsqueda pedida: un motor que la
        // ignore devolvería la primera página sin filtrar disfrazada de
        // resultado de búsqueda en toda la bandeja.
        if (!page || (page.priorityOnly && !recent.every(isPriority))
            || (page.query ?? '') !== needle) {
            throw new Error('Invalid alert inbox page');
        }
        if (page.priorityOnly === priorityOnly) return { recent, page };
        // Durante el despliegue, el motor anterior devuelve el historial al
        // agotarse la prioridad. Solo se corrige ese caso con total verificado.
        if (priorityOnly && actionableCount(page.openCount) === 0 && !recent.some(isPriority)) {
            return { recent: [], page: { ...page, priorityOnly: true, offset: 0, query: needle || null, filteredTotal: needle ? 0 : null } };
        }
        throw new Error('Unexpected alert inbox filter');
    } catch (error) {
        // Despliegue escalonado: solo el 404 de un motor anterior permite
        // mostrar una muestra local, siempre identificada como tal.
        if (error instanceof AppError && error.statusCode === 404 && offset === 0 && priorityOnly && !needle) {
            return { recent: await getRecentTriggeredAlerts(30), page: null };
        }
        throw error;
    }
}

export type AlertTriageAction = components['schemas']['ResearchAlertAction']['action'];
export type AlertAnalysisRead = components['schemas']['AlertAnalysisReadOut'];
export type AlertAnalysisVersion = components['schemas']['AlertAnalysisVersionOut'];

const ALERT_TRIAGE_ACTIONS: readonly AlertTriageAction[] = ['acknowledge', 'resolve', 'snooze', 'reopen'];

function positiveAlertId(alertId: number): number {
    if (!Number.isInteger(alertId) || alertId <= 0) {
        throw new ValidationError('Alerta no válida', 'alertId');
    }
    return alertId;
}

/** POST /api/alerts/{alert_id}/action — reconoce, resuelve o silencia una alerta disparada. */
export async function actOnTriggeredAlert(
    alertId: number,
    action: AlertTriageAction,
    snoozedUntil?: string | null,
): Promise<TriggeredAlertDelivery> {
    await requireAuthenticatedUser();
    const validId = positiveAlertId(alertId);
    if (!ALERT_TRIAGE_ACTIONS.includes(action)) {
        throw new ValidationError('Acción no válida', 'action');
    }
    const row = await researchRequest<ResearchAlertRow>(`/api/alerts/${validId}/action`, {
        method: 'POST',
        body: jsonBody({
            action,
            actor: 'user',
            ...(snoozedUntil !== undefined ? { snoozed_until: snoozedUntil } : {}),
        }),
    });
    await invalidateAlertCaches();
    return toTriggeredAlert(row);
}

/** GET /api/alerts/{alert_id}/analysis — lee el análisis estructurado de la alerta. */
export async function getAlertAnalysis(alertId: number): Promise<AlertAnalysisRead> {
    await requireAuthenticatedUser();
    const validId = positiveAlertId(alertId);
    return researchRequest<AlertAnalysisRead>(`/api/alerts/${validId}/analysis`);
}

export interface AlertTickerQuote {
    symbol: string;
    price: number;
    currency: string | null;
    tradingDate: string | null;
}

/** Cotización actual y divisa de listado para ayudar a fijar umbrales de precio. */
export async function getAlertTickerQuote(symbol: string): Promise<AlertTickerQuote | null> {
    await requireAuthenticatedUser();
    const clean = symbol.trim().toUpperCase();
    if (!/^[A-Z0-9.\-]{1,20}$/.test(clean)) return null;
    try {
        const quote = await cachedFetch(
            `alerts:quote:${clean}`,
            () => researchRequest<ExtendedQuote>(`/api/companies/${encodeURIComponent(clean)}/extended-quote`),
            30,
        );
        if (!quote || typeof quote.price !== 'number' || !Number.isFinite(quote.price) || quote.price <= 0) {
            return null;
        }
        const unit = chartPriceUnit(quote.currency);
        const divisor = unit?.divisor ?? 1;
        const currency = unit?.currency ?? (quote.currency ? quote.currency.trim().toUpperCase() : null);
        return {
            symbol: clean,
            price: quote.price / divisor,
            currency,
            tradingDate: quote.trading_date ?? quote.regular_close_date ?? null,
        };
    } catch {
        return null;
    }
}

/** Resumen del backlog: qué cambió, si requiere acción y reglas por origen. */
export interface AlertBacklogSummary {
    openFacts: number;
    bySeverity: Record<'critical' | 'high' | 'medium' | 'low' | 'info', number>;
    actionRequired: number;
    requiresAction: boolean;
    groupedCopies: number;
    acknowledgedFacts: number;
    /** Caducados baja/info 30+ días: fuera del abierto, archivales. */
    staleFacts: number;
    archiveCandidates: number;
    archiveMinAgeDays: number;
    oldestOpenDays: number | null;
    rules: {
        total: number;
        mine: number;
        automatic: number;
        unknown: number;
        automaticBulkSnoozed: number;
    };
}

interface AlertBacklogSummaryRow {
    open_facts: number;
    by_severity: AlertBacklogSummary['bySeverity'];
    action_required: number;
    requires_action: boolean;
    grouped_copies: number;
    acknowledged_facts?: number;
    stale_facts?: number;
    archive_candidates: number;
    archive_min_age_days: number;
    oldest_open_days: number | null;
    rules: {
        total: number;
        mine: number;
        automatic: number;
        unknown: number;
        automatic_bulk_snoozed: number;
    };
}

/** GET /api/alerts/backlog/summary — una lectura, sin estimar desde la página. */
export async function getAlertBacklogSummary(scope: 'full' | 'home' = 'full'): Promise<AlertBacklogSummary> {
    await requireAuthenticatedUser();
    // En Inicio no se debe repetir el escaneo cuando la tarjeta ya ha
    // agotado su espera. La bandeja completa conserva su presupuesto.
    const row = await researchRequest<AlertBacklogSummaryRow>('/api/alerts/backlog/summary',
        scope === 'home'
            ? { timeoutMs: HOME_ALERT_AUXILIARY_MS, retryOnTimeout: false, retryOnRateLimit: false }
            : undefined);
    return {
        openFacts: row.open_facts,
        bySeverity: row.by_severity,
        actionRequired: row.action_required,
        requiresAction: row.requires_action,
        groupedCopies: row.grouped_copies,
        acknowledgedFacts: row.acknowledged_facts ?? 0,
        staleFacts: row.stale_facts ?? 0,
        archiveCandidates: row.archive_candidates,
        archiveMinAgeDays: row.archive_min_age_days,
        oldestOpenDays: row.oldest_open_days,
        rules: {
            total: row.rules.total,
            mine: row.rules.mine,
            automatic: row.rules.automatic,
            unknown: row.rules.unknown,
            automaticBulkSnoozed: row.rules.automatic_bulk_snoozed,
        },
    };
}

export interface ArchiveBacklogResult {
    dryRun: boolean;
    scanned: number;
    candidates: number;
    archived: number;
    kept: number;
}

/**
 * POST /api/alerts/backlog/archive — poda en bloque de avisos viejos ya
 * baja/info. Con dryRun solo cuenta; archivar exige dryRun=false y la
 * confirmación previa en la vista. Nunca toca crítica/alta efectiva.
 */
export async function archiveAlertBacklog(dryRun: boolean): Promise<ArchiveBacklogResult> {
    await requireAuthenticatedUser();
    if (typeof dryRun !== 'boolean') throw new ValidationError('Acción no válida', 'dryRun');
    const row = await researchRequest<{
        dry_run: boolean; scanned: number; candidates: number; archived: number; kept: number;
    }>('/api/alerts/backlog/archive', {
        method: 'POST',
        body: jsonBody({ dry_run: dryRun }),
    });
    if (!dryRun && row.archived > 0) await invalidateAlertCaches();
    return {
        dryRun: row.dry_run,
        scanned: row.scanned,
        candidates: row.candidates,
        archived: row.archived,
        kept: row.kept,
    };
}

/** Pausa en bloque solo las reglas automáticas; las propias no se tocan. */
export async function bulkSnoozeAutomaticRules(days: number): Promise<{ snoozed: number; snoozedUntil: string }> {
    await requireAuthenticatedUser();
    if (!Number.isInteger(days) || days < 1 || days > 90) {
        throw new ValidationError('Plazo no válido', 'days');
    }
    const row = await researchRequest<{ snoozed: number; snoozed_until: string }>(
        '/api/alerts/rules/bulk-snooze-automatic',
        { method: 'POST', body: jsonBody({ days }) },
    );
    await invalidateAlertCaches();
    return { snoozed: row.snoozed, snoozedUntil: row.snoozed_until };
}

/** Deshace la pausa en bloque sin tocar silencios puestos a mano. */
export async function bulkUnsnoozeAutomaticRules(): Promise<{ restored: number }> {
    await requireAuthenticatedUser();
    const row = await researchRequest<{ restored: number }>(
        '/api/alerts/rules/bulk-unsnooze-automatic',
        { method: 'POST', body: jsonBody({}) },
    );
    await invalidateAlertCaches();
    return { restored: row.restored };
}
