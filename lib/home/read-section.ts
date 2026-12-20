import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { AlertChannelSummary } from '@/lib/alerts/channel-status';
import { parseOpenAlertsCount, type OpenAlertsCount } from '@/lib/alerts/badge';
import type { HomeWatchlistPreview } from '@/lib/actions/home-overview.actions';
import type { PortfolioSummary } from '@/lib/actions/portfolio.actions';
import { sectionErrorKey } from '@/lib/section-error';

export const HOME_SECTION_TIMEOUT_MS = 8_000;
/** Cola y canales son complementos de la tarjeta, no el límite de toda la sección. */
export const HOME_ALERT_AUXILIARY_MS = 2_000;
const GENERIC = 'ui.sectionError.generic';
const TIMEOUT = 'ui.sectionError.timeout';
const ERROR_KEYS = [GENERIC, TIMEOUT, 'ui.sectionError.network', 'ui.sectionError.session', 'ui.sectionError.server', 'ui.sectionError.rateLimit'] as const;
export type HomeSectionError = (typeof ERROR_KEYS)[number];
const isSectionError = (value: unknown): value is HomeSectionError => ERROR_KEYS.some((key) => key === value);
export function safeSectionError(error: unknown): HomeSectionError {
    const key = sectionErrorKey(error);
    return isSectionError(key) ? key : GENERIC;
}
const record = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value);
const text = (value: unknown): value is string => typeof value === 'string';
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const count = (value: unknown): value is number => finite(value) && Number.isSafeInteger(value) && value >= 0;
const nullableText = (value: unknown) => value === null || text(value);
const nullableNumber = (value: unknown) => value === null || finite(value);
const optionalText = (value: unknown) => value === undefined || nullableText(value);
const optionalNumber = (value: unknown) => value === undefined || finite(value);
const httpUrl = (value: unknown) => {
    if (!text(value)) return false;
    try {
        const { protocol } = new URL(value);
        return protocol === 'https:' || protocol === 'http:';
    } catch {
        return false;
    }
};
const symbol = (value: unknown): value is string => text(value) && value.trim().length > 0;

// Valida los campos que lee Inicio; los campos extra no se descartan para
// mantener el contrato del caché y de los componentes hijos.
export const isPortfolioSection = (value: unknown): value is PortfolioSummary => record(value)
    && [value.totalValue, value.equityValue, value.cash].every(finite)
    && [value.totalCost, value.totalGain, value.totalGainPercent].every(nullableNumber)
    && (value.baseCurrency === undefined || text(value.baseCurrency)) && optionalNumber(value.cashAssets) && optionalNumber(value.marginDebt)
    && optionalText(value.valuedAt) && (value.status === undefined || (text(value.status) && ['ok', 'incomplete_fx', 'incomplete_valuation'].includes(value.status)))
    && Array.isArray(value.holdings) && value.holdings.every((h: unknown) => record(h) && symbol(h.symbol)
        && finite(h.quantity) && [h.avgPrice, h.value, h.cost, h.gain, h.gainPercent].every(nullableNumber) && nullableNumber(h.currentPrice)
        && text(h.nativeCurrency) && text(h.baseCurrency) && typeof h.fxMissing === 'boolean' && typeof h.valueMissing === 'boolean'
        && (h.quoteMissing === undefined || typeof h.quoteMissing === 'boolean') && optionalText(h.costReviewMessage)
        && (h.pnlBasis === undefined || h.pnlBasis === null || h.pnlBasis === 'last_sell') && optionalText(h.markDate)
        && (h.valuationHold == null || (record(h.valuationHold) && text(h.valuationHold.reason) && nullableText(h.valuationHold.effectiveDate))));

// AlertRuleOut.rule_type is an open string. It includes thesis rules and legacy
// rows; only the renderer decides whether a price-specific label makes sense.
export type HomeAlertRule = { _id: string; symbol: string; type: string; name?: string | null; severity?: string | null; condition: { operator?: unknown; value?: unknown } };
export type HomeAlerts = {
    rules: HomeAlertRule[];
    total?: number;
    triggered: TriggeredAlertDelivery[];
    /** Estado real de canales (sin correo ni dispositivos: solo estados).
     *  Ausente en respuestas/cachés anteriores a este campo. */
    channels?: AlertChannelSummary | null;
    /** Conteo canónico de abiertas por severidad: el mismo
     *  OpenAlertsCount de la campana y la bandeja («por revisar» =
     *  crítica+alta). Sustituye al resumen de backlog, que numeraba
     *  otra cosa en Inicio («3 requieren acción hoy» frente a 74 en
     *  la campana). Null si no se pudo leer; ausente en cachés
     *  anteriores a este campo (se trata como no leído, nunca cero). */
    openCount?: OpenAlertsCount | null;
    /** Fecha de la proyección de la bandeja que trae `triggered` y
     *  `openCount` (misma foto). Null en la muestra de reserva o en
     *  cachés anteriores: no se inventa fecha. */
    queueAsOf?: string | null;
    /** La cola no es la foto exacta vigente: proyección fechada en
     *  refresco o muestra de reserva filtrada a accionables. Inicio
     *  lo declara en vez de mezclarla con reglas frescas en silencio. */
    queueStale?: boolean;
};

const channelInfo = (value: unknown) => record(value)
    && typeof value.state === 'string' && ['on', 'off', 'unknown'].includes(value.state)
    && typeof value.reason === 'string';
const isChannels = (value: unknown) => value === undefined || value === null || (record(value)
    && typeof value.hasActiveOutbound === 'boolean' && typeof value.allKnown === 'boolean'
    && typeof value.typeOnlyApp === 'boolean'
    && [value.inApp, value.telegram, value.email, value.push].every(channelInfo));
const isOpenCount = (value: unknown) => value === undefined || value === null
    || parseOpenAlertsCount(value) !== null;
export const isAlertsSection = (value: unknown): value is HomeAlerts => record(value)
    && isChannels(value.channels) && isOpenCount(value.openCount)
    && (value.queueAsOf === undefined || value.queueAsOf === null
        || (text(value.queueAsOf) && Number.isFinite(Date.parse(value.queueAsOf))))
    && (value.queueStale === undefined || typeof value.queueStale === 'boolean')
    && Array.isArray(value.rules) && (value.total === undefined || (count(value.total) && value.total >= value.rules.length))
    && value.rules.every((rule: unknown) => record(rule) && symbol(rule._id) && text(rule.symbol) && symbol(rule.type)
        && optionalText(rule.name) && optionalText(rule.severity) && record(rule.condition))
    && Array.isArray(value.triggered) && value.triggered.every((item: unknown) => record(item)
        && count(item.id) && [item.title, item.message, item.severity, item.alert_type, item.createdAt].every(text)
        && [item.ticker, item.companyName, item.eventDate, item.eventDateSource, item.eventForm, item.eventHeadline].every(optionalText) && (item.sourceUrl == null || httpUrl(item.sourceUrl)));

export const isWatchlistSection = (value: unknown): value is HomeWatchlistPreview => record(value)
    && value.unavailable === false && count(value.total) && Array.isArray(value.items) && value.total >= value.items.length
    && value.items.every((item: unknown) => record(item) && symbol(item.symbol) && text(item.name)
        && nullableNumber(item.price) && nullableText(item.currency) && nullableNumber(item.changePercent)
        && (item.priceKind === null || item.priceKind === 'live' || item.priceKind === 'close') && nullableText(item.priceAsOf));

export const isThesisSection = (value: unknown): value is { tickers: string[] | null } => record(value)
    && (value.tickers === null || (Array.isArray(value.tickers) && value.tickers.every(symbol)));

export type HomeUrl = '/api/home/portfolio' | '/api/home/alerts' | '/api/home/thesis' | `/api/home/watchlist?limit=${number}`;
export type HomeSectionResult<T> = { data: T; error: HomeSectionError | null };

const TRANSIENT_SECTION_ERRORS: ReadonlySet<HomeSectionError> = new Set([
    'ui.sectionError.timeout', 'ui.sectionError.network', 'ui.sectionError.server',
]);

/**
 * Lectura de sección con reintento único opcional ante fallo transitorio
 * (timeout/red/servidor): la primera carga en frío puede agotar el
 * presupuesto mientras calienta las cachés del servidor y el reintento
 * manual salía bien, así que Inicio enseñaba error en la primera carga
 * y dato al pulsar Reintentar (re-test 2026-12-18). Sesión, límite y
 * respuesta inválida no se reintentan: repetirlos no los arregla.
 */
export async function readHomeSection<T>(
    url: HomeUrl,
    isData: (value: unknown) => value is T,
    fallback: T,
    signal: AbortSignal,
    options?: { retryTransientOnce?: boolean },
): Promise<HomeSectionResult<T>> {
    const first = await readHomeSectionOnce(url, isData, fallback, signal);
    if (!options?.retryTransientOnce || !first.error
        || !TRANSIENT_SECTION_ERRORS.has(first.error) || signal.aborted) return first;
    return readHomeSectionOnce(url, isData, fallback, signal);
}

async function readHomeSectionOnce<T>(url: HomeUrl, isData: (value: unknown) => value is T, fallback: T, signal: AbortSignal): Promise<HomeSectionResult<T>> {
    const request = new AbortController();
    const cancel = () => request.abort();
    if (signal.aborted) return { data: fallback, error: GENERIC };
    signal.addEventListener('abort', cancel, { once: true });
    let timer: ReturnType<typeof setTimeout> | undefined;
    const interrupt = new Promise<HomeSectionResult<T>>((resolve) => {
        request.signal.addEventListener('abort', () => resolve({ data: fallback, error: GENERIC }), { once: true });
        timer = setTimeout(() => {
            resolve({ data: fallback, error: TIMEOUT });
            cancel();
        }, HOME_SECTION_TIMEOUT_MS);
    });
    const load = async (): Promise<HomeSectionResult<T>> => {
        try {
            const response = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store', signal: request.signal });
            if (!response.ok) return { data: fallback, error: safeSectionError(new Error(String(response.status))) };
            const payload: unknown = await response.json();
            if (record(payload) && Object.hasOwn(payload, 'data')) {
                if (payload.error === null && isData(payload.data)) return { data: payload.data, error: null };
                if (isSectionError(payload.error)) return { data: fallback, error: payload.error };
            }
        } catch (error) {
            return { data: fallback, error: safeSectionError(error) };
        }
        return { data: fallback, error: GENERIC };
    };
    try {
        // El presupuesto cubre las cabeceras y el cuerpo. El resultado se
        // libera incluso si un intermediario no respeta AbortSignal.
        return await Promise.race([load(), interrupt]);
    } finally {
        clearTimeout(timer);
        // El listener de abort NO se retira al terminar: el signal que
        // recibió fetch debe seguir espejando al del llamador (cambio de
        // cuenta/desmontaje abortan también una lectura ya resuelta, y
        // quien mire ese signal ve el aborto). Es { once: true } sobre
        // un signal por efecto que el propio llamador aborta al limpiar,
        // así que no acumula: muere con ese aborto.
    }
}
