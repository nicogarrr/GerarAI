'use client';

import { Fragment, Suspense, useEffect, useRef, useState, type ReactNode } from 'react';
import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { Bell, Check, EyeOff, FileSearch, History, Plus, RefreshCcw, Send } from 'lucide-react';
// Espejo de la validación de createAlert (lib/actions/alerts.actions.ts).
const ALERT_SYMBOL_PATTERN = /^[A-Z0-9.\-]{1,20}$/;

import { actOnTriggeredAlert, createAlertResult, deleteAlert, getAlertAnalysis, getAlertTickerQuote, setAlertSnooze, updateAlert, type Alert, type AlertAnalysisRead, type AlertsLoadCause, type AlertTickerQuote, type AlertType, type CreateAlertInput, type TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { TelegramStatus } from '@/lib/actions/telegram.actions';
import { fetchAlertsOverview } from '@/lib/alerts/alerts-overview-fetch';
import { fetchAlertInbox } from '@/lib/alerts/alerts-inbox-fetch';
import { decrementOpenCount, parseOpenAlertsCount } from '@/lib/alerts/badge';
import { ALERT_INBOX_REFRESH, ALERT_RULES_REFRESH, ALERTS_RATE_RETRY_MS, ALERTS_READ_TIMEOUT_MS, ALERTS_STALE_POLL_MAX, ALERTS_STALE_POLL_MS, alertsStaleUpdating, publishInboxCount, type AlertInboxMeta } from '@/lib/alerts/inbox';
import AlertInboxPager from '@/components/alerts/AlertInboxPager';
import { AlertBacklogPanel } from '@/components/alerts/AlertBacklogPanel';
import { fetchDeliveryChannels, type DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import { ruleChannelSummaries, summarizeAlertChannels } from '@/lib/alerts/channel-status';
import { AlertChannelSummary } from '@/components/alerts/AlertChannelSummary';
import { readCachedAlertsOverview, writeCachedAlertsOverview, type CachedAlertsOverview } from '@/lib/alerts/alerts-cache';
import { StaleDataBanner } from '@/components/ui/stale-data-banner';
import { InfoTip } from '@/components/ui/info-tip';
import { parseLocalizedNumberDetailed } from '@/lib/i18n/parse-number';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { Input } from '@/components/ui/input';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { Label } from '@/components/ui/label';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import SectionLoadError from '@/components/system/SectionLoadError';
import { classifyError, getFriendlyErrorMessage, isNextRedirectError } from '@/lib/types/errors';
import { useT, useLocale, useFormat } from '@/lib/i18n/client';
import { formatAlertThreshold } from '@/lib/format';
import TriggeredAlertEvidence from '@/components/alerts/TriggeredAlertEvidence';
import { alertCardCopy } from '@/lib/alerts/card-copy';
import { alertPortfolioScope, dedupeTriggeredAlerts, displaySeverity, groupTriggeredAlerts, isActionable, triageTriggeredView } from '@/lib/alerts/triggered-groups';
import { etiquetaCanal, etiquetaErrorEntrega, etiquetaEstadoEntrega } from '@/lib/alerts/delivery-labels';
import { alertSkipNote } from '@/lib/alerts/skip-note';
import { alertPriceView } from '@/lib/alerts/price-view';
import { AlertsList } from '@/components/alerts/AlertsList';
import { ALERT_SEVERITIES, DEFAULT_ALERT_SEVERITY, normalizeAlertSeverity, type AlertSeverity } from '@/lib/alerts/severity';
import { matchesTickerQuery } from '@/lib/alerts/list-view';
import { runBulk } from '@/lib/alerts/bulk-run';
import { researchHref } from '@/lib/research/research-href';

const isAlertType = (value: string | null | undefined): value is AlertType =>
    value === 'price_above' || value === 'price_below' || value === 'price_change' || value === 'news' || value === 'earnings';

function optionalAction<T>(getter: () => T): T | undefined {
    try {
        const fn = getter();
        return typeof fn === 'function' ? fn : undefined;
    } catch {
        return undefined;
    }
}

/** Fecha local YYYY-MM-DD `days` días después de hoy (valor de `<input type="date">`). */
function localDateAfter(days: number): string {
    const date = new Date();
    date.setDate(date.getDate() + days);
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${date.getFullYear()}-${month}-${day}`;
}

/**
 * Fin del día LOCAL de una fecha YYYY-MM-DD, en ISO.
 *
 * El silencio dura hasta el último minuto del día elegido por el usuario: usar
 * medianoche UTC adelantaría o retrasaría el corte varias horas.
 */
function endOfLocalDay(value: string): string | null {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) return null;
    const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 23, 59, 59);
    return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** Instante (ms) del silencio si sigue vigente; null si no hay o ya caducó. */
function activeSnooze(iso: string | null | undefined): number | null {
    if (!iso) return null;
    const until = Date.parse(iso);
    return Number.isFinite(until) && until > Date.now() ? until : null;
}

/** No mostrar un cierre o una variación no nulos como cero. */
function observationPrecision(value: number): Intl.NumberFormatOptions {
    const magnitude = Math.abs(value);
    return magnitude > 0 && magnitude < 0.0001
        ? { maximumSignificantDigits: 4 }
        : { maximumFractionDigits: 4 };
}

/**
 * Campos del formulario que comparten el alta y la edición (símbolo, tipo,
 * operador, umbral y prioridad). Los ids se pasan para que cada diálogo
 * conserve sus etiquetas accesibles (`htmlFor`) sin colisiones cuando los
 * dos existen. La prioridad elegida se guarda en la regla y cada disparo
 * la hereda: la bandeja y los contadores leen esa severidad efectiva.
 */
function AlertFormFields({
    ids,
    value,
    onChange,
    onQuoteChange,
}: {
    ids: { symbol: string; type: string; operator: string; value: string; severity: string };
    value: CreateAlertInput;
    onChange: (next: CreateAlertInput) => void;
    /** Cotización comprobada para el símbolo actual (null = sin precio). */
    onQuoteChange?: (symbol: string, quote: AlertTickerQuote | null, checked: boolean) => void;
}) {
    const ti = useT();
    const f = useFormat();
    const [quoteState, setQuoteState] = useState<{
        symbol: string;
        loading: boolean;
        quote: AlertTickerQuote | null;
    }>({ symbol: '', loading: false, quote: null });
    const [quoteRetry, setQuoteRetry] = useState(0);
    const onQuoteChangeRef = useRef(onQuoteChange);
    // Último callback sin escribir el ref durante el render: este efecto va
    // declarado antes que el que avisa de la cotización, así que al correr
    // aquel el ref ya apunta al callback de este commit.
    useEffect(() => { onQuoteChangeRef.current = onQuoteChange; });

    const cleanSymbol = value.symbol.trim().toUpperCase();
    const validSymbol = ALERT_SYMBOL_PATTERN.test(cleanSymbol);

    useEffect(() => {
        const fetchQuote = optionalAction(() => getAlertTickerQuote);
        if (!validSymbol || !fetchQuote) {
            return;
        }
        let cancelled = false;
        const timer = setTimeout(() => {
            setQuoteState({ symbol: cleanSymbol, loading: true, quote: null });
            Promise.resolve(fetchQuote(cleanSymbol))
                .then((result) => {
                    if (cancelled) return;
                    setQuoteState({ symbol: cleanSymbol, loading: false, quote: result ?? null });
                })
                .catch(() => {
                    if (cancelled) return;
                    setQuoteState({ symbol: cleanSymbol, loading: false, quote: null });
                });
        }, 180);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [cleanSymbol, validSymbol, quoteRetry]);

    const currentQuote = validSymbol && quoteState.symbol === cleanSymbol ? quoteState.quote : null;
    const quoteLoading = validSymbol && quoteState.symbol === cleanSymbol && quoteState.loading;
    const quoteChecked = validSymbol && quoteState.symbol === cleanSymbol && !quoteState.loading;
    // El alta necesita saber si hay precio evaluado para ESTE símbolo:
    // sin este aviso el botón «Crear alerta» no podía distinguir una
    // cotización cargada de un «Precio actual: N/D».
    useEffect(() => {
        onQuoteChangeRef.current?.(cleanSymbol, currentQuote, quoteChecked);
    }, [cleanSymbol, currentQuote, quoteChecked]);

    const alertTypeLabels: Record<AlertType, string> = {
        price_above: ti('alerts.types.priceAbove'),
        price_below: ti('alerts.types.priceBelow'),
        price_change: ti('alerts.types.priceChange'),
        news: ti('alerts.types.news'),
        earnings: ti('alerts.types.earnings'),
    };
    return (
        <>
            <div>
                <Label htmlFor={ids.symbol} className="text-gray-300">{ti('alerts.form.symbol')}</Label>
                <TickerSearchInput
                    id={ids.symbol}
                    value={value.symbol}
                    onValueChange={(symbol) => onChange({ ...value, symbol: symbol.toUpperCase() })}
                    onSelect={(stock) => onChange({ ...value, symbol: stock.symbol.toUpperCase() })}
                    placeholder="AAPL"
                    ariaLabel={ti('alerts.form.symbol')}
                    className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm w-full"
                />
                {validSymbol && (value.type === 'price_above' || value.type === 'price_below' || value.type === 'price_change') ? (
                    quoteLoading ? (
                        <p className="mt-1.5 text-sm text-gray-300">{ti('alerts.form.currentPriceLoading')}</p>
                    ) : currentQuote ? (
                        <p className="mt-1.5 text-base text-gray-200 tabular-nums">
                            {ti('alerts.form.currentPriceLabel', {
                                price: f.formatNumber(currentQuote.price, { maximumFractionDigits: 4 }) + (currentQuote.currency ? ` ${currentQuote.currency}` : ''),
                            })}
                            {currentQuote.tradingDate ? (
                                <span className="text-sm text-gray-400"> · {ti('researchShared.sessionDate', { date: f.formatMarketDate(currentQuote.tradingDate) })}</span>
                            ) : null}
                        </p>
                    ) : quoteChecked ? (
                        <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-gray-400">
                            {ti('alerts.form.currentPriceUnavailable')}
                            <Button type="button" variant="outline" size="sm"
                                onClick={() => setQuoteRetry((retry) => retry + 1)}
                                className="min-h-[44px] px-3 text-sm">
                                {ti('alerts.form.retryQuote')}
                            </Button>
                        </p>
                    ) : null
                ) : null}
            </div>
            <div>
                <Label htmlFor={ids.type} className="text-gray-300">{ti('alerts.form.type')}</Label>
                <Select
                    value={value.type}
                    onValueChange={(type: AlertType) =>
                        onChange({
                            ...value,
                            type,
                            // La dirección de price_above/price_below ya la anuncia el
                            // tipo y el motor evalúa el OPERADOR: sin sincronizarlos se
                            // guardaba price_below con '>' y la alerta saltaba al revés
                            // de lo que prometía su etiqueta. En price_change la
                            // dirección sí la elige el usuario, así que se conserva.
                            condition: {
                                ...value.condition,
                                operator:
                                    type === 'price_above'
                                        ? '>'
                                        : type === 'price_below'
                                          ? '<'
                                          : value.condition.operator,
                            },
                        })
                    }
                >
                    <SelectTrigger id={ids.type} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent className="bg-surface-2 border-gray-600">
                        {Object.entries(alertTypeLabels).map(([option, label]) => (
                            <SelectItem key={option} value={option}>{label}</SelectItem>
                        ))}
                    </SelectContent>
                </Select>
            </div>
            <div>
                <Label htmlFor={ids.severity} className="text-gray-300">{ti('alerts.form.severity')}</Label>
                <Select
                    value={normalizeAlertSeverity(value.severity)}
                    onValueChange={(severity: AlertSeverity) => onChange({ ...value, severity })}
                >
                    <SelectTrigger id={ids.severity} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent className="bg-surface-2 border-gray-600">
                        {ALERT_SEVERITIES.map((severity) => (
                            <SelectItem key={severity} value={severity}>
                                {ti(severity === 'critical'
                                    ? 'alerts.triggered.groupSeverityCritical'
                                    : severity === 'high'
                                      ? 'alerts.triggered.groupSeverityHigh'
                                      : severity === 'medium'
                                        ? 'alerts.triggered.groupSeverityMedium'
                                        : 'alerts.triggered.groupSeverityLow')}
                            </SelectItem>
                        ))}
                    </SelectContent>
                </Select>
                <p className="mt-1 text-sm text-gray-400">{ti('alerts.form.severityNote')}</p>
            </div>
            {(value.type === 'price_above' || value.type === 'price_below' || value.type === 'price_change') && (
                <>
                    {value.type === 'price_change' && (
                        <div>
                            <Label htmlFor={ids.operator} className="text-gray-300">{ti('alerts.form.operator')}</Label>
                            <Select
                                value={value.condition.operator === '<' ? '<' : '>'}
                                onValueChange={(operator: CreateAlertInput['condition']['operator']) =>
                                    onChange({ ...value, condition: { ...value.condition, operator } })
                                }
                            >
                                <SelectTrigger id={ids.operator} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-surface-2 border-gray-600">
                                    {/* Solo las dos direcciones que la etiqueta sabe pintar
                                        («mayor/menor a X%»): '>=', '<=' y '==' se disparaban
                                        bien pero se anunciaban como «menor». */}
                                    <SelectItem value=">">{ti('alerts.form.operatorGt')}</SelectItem>
                                    <SelectItem value="<">{ti('alerts.form.operatorLt')}</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                    )}
                    <div>
                        <Label htmlFor={ids.value} className="text-gray-300">
                            {value.type === 'price_change' ? ti('alerts.form.valuePercent') : ti('alerts.form.valuePrice')}
                        </Label>
                        <Input
                            id={ids.value}
                            // type="text" (no "number"): el input numérico rechaza la
                            // coma decimal, así que un umbral es-ES ("1522,60")
                            // llegaba vacío a parseLocalizedNumber. inputMode="decimal"
                            // conserva el teclado numérico en móvil.
                            type="text"
                            inputMode="decimal"
                            value={String(value.condition.value)}
                            onChange={(event) =>
                                onChange({ ...value, condition: { ...value.condition, value: event.target.value } })
                            }
                            placeholder={value.type === 'price_change' ? ti('alerts.form.percentPlaceholder') : ti('alerts.form.pricePlaceholder')}
                            className="bg-surface-2 border-gray-600 text-gray-100 tabular-nums h-11 text-base sm:h-9 sm:text-sm"
                        />
                        {(value.type === 'price_above' || value.type === 'price_below') && currentQuote ? (
                            <div className="mt-2 flex flex-wrap gap-1.5">
                                {([-10, -5, 5, 10] as const).map((pct) => {
                                    const label = (pct > 0 ? '+' : '') + String(pct) + '%';
                                    const computed = currentQuote.price * (1 + pct / 100);
                                    // IAW-15: el prefill del umbral usa el formateador compartido
                                    // (mismo locale que el parser de la entrada: parseLocalizedNumberDetailed
                                    // acepta los grupos de miles estrictos que emite formatNumber).
                                    const formatted = f.formatNumber(computed, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
                                    return (
                                        <Button
                                            key={pct}
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            aria-label={ti('alerts.form.offsetAria', { offset: label })}
                                            onClick={() =>
                                                // El atajo fija el umbral respecto al precio actual: su signo
                                                // decide la dirección. Sin ajustar el tipo, «-10%» con
                                                // «por encima de» creaba una alerta que ya se cumplía.
                                                onChange({
                                                    ...value,
                                                    type: pct < 0 ? 'price_below' : 'price_above',
                                                    condition: { ...value.condition, value: formatted },
                                                })
                                            }
                                            className="min-h-[44px] px-3 text-sm tabular-nums"
                                        >
                                            {label}
                                        </Button>
                                    );
                                })}
                            </div>
                        ) : null}
                        {value.type !== 'price_change' ? (
                            <p className="mt-1 text-sm text-gray-400">
                                {ti('alerts.form.thresholdNote')}
                            </p>
                        ) : null}
                    </div>
                </>
            )}
        </>
    );
}

function AlertsManager({ userId, deliveryChannels, defaultAlertType = 'price_above' }: { userId?: string | null; deliveryChannels?: ReactNode; defaultAlertType?: AlertType }) {
    const cache = usePrivateViewCache();
    const cardT = useT();
    const cardLocale = useLocale();
    const searchParams = useSearchParams();
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    const alertTypeLabels: Record<AlertType, string> = {
        price_above: ti('alerts.types.priceAbove'),
        price_below: ti('alerts.types.priceBelow'),
        price_change: ti('alerts.types.priceChange'),
        news: ti('alerts.types.news'),
        earnings: ti('alerts.types.earnings'),
    };
    const [alerts, setAlerts] = useState<Alert[]>([]);
    const [, refreshSnoozeStatus] = useState(0);
    useEffect(() => {
        if (!alerts.some((alert) => alert.snoozedUntil)) return;
        let timer: number | undefined;
        const schedule = () => {
            window.clearTimeout(timer);
            const now = Date.now();
            let next = Infinity;
            for (const alert of alerts) {
                const until = Date.parse(alert.snoozedUntil ?? '');
                if (until > now && until < next) next = until;
            }
            if (Number.isFinite(next)) {
                // El navegador limita el retraso a un entero de 32 bits.
                timer = window.setTimeout(update, Math.min(next - now, 2_147_483_647));
            }
        };
        const update = () => {
            refreshSnoozeStatus((version) => version + 1);
            schedule();
        };
        const onVisible = () => {
            if (document.visibilityState === 'visible') update();
        };
        schedule();
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            window.clearTimeout(timer);
            document.removeEventListener('visibilitychange', onVisible);
        };
    }, [alerts]);

    const [loading, setLoading] = useState(true);
    /** Secuencia de recargas: manda la última; las tardías se descartan. */
    const loadSeq = useRef(0);
    const initialLoadStarted = useRef(false);
    const activeMount = useRef(false);
    const [ready, setReady] = useState(false);
    const [loadError, setLoadError] = useState<{ message: string; cause: AlertsLoadCause } | null>(null);
    /** Fecha de la copia guardada que se está enseñando (null = dato fresco). */
    const [cachedAt, setCachedAt] = useState<string | null>(null);
    const [showingCache, setShowingCache] = useState(false);
    // The ref is updated synchronously before exposing stale data. Old retry
    // callbacks can survive a render and must recheck it before any mutation.
    const staleRef = useRef(false);
    const mayMutate = () => activeMount.current && !staleRef.current && (cache?.active() ?? true);
    // Deep-link desde QuickAlertButton (/alerts?symbol=MSFT&type=price_below&value=300):
    // el diálogo arranca abierto y pre-rellenado desde la URL, sin efecto.
    const [open, setOpen] = useState(() => searchParams.get('symbol') !== null);
    /** Borrado en curso: sin esto el boton se puede pulsar dos veces. */
    const [deleting, setDeleting] = useState<string | null>(null);
    const [confirmAlert, setConfirmAlert] = useState<Alert | null>(null);
    /** Borrado en lote pendiente de confirmar (A13-F2a). */
    const [confirmBulk, setConfirmBulk] = useState<Alert[] | null>(null);
    /** Una acción en lote está en curso: bloquea los botones del lote. */
    const [bulkWorking, setBulkWorking] = useState(false);
    /** Progreso del lote en curso (n de m): con 50 por página, un lote sin
     *  progreso parecía colgado. */
    const [bulkProgress, setBulkProgress] = useState<{ done: number; total: number } | null>(null);
    /** Alta en curso: igual que el borrado, doble click = alerta duplicada. */
    const [creating, setCreating] = useState(false);
    // Fallo de ALTA con el motor caído: se muestra y se reintenta DENTRO del
    // diálogo. El toast con acción quedaba inutilizable bajo el modal: el
    // click caía en el overlay y cerraba el formulario, y Tab no alcanzaba
    // el botón dentro del focus-trap de Radix.
    const [createError, setCreateError] = useState<string | null>(null);
    const createErrorRef = useRef<HTMLDivElement | null>(null);
    /** Estado de entrega del motor (evaluacion cada 5 min + Telegram). */
    const [telegram, setTelegram] = useState<TelegramStatus | null>(null);
    const [overviewSettled, setOverviewSettled] = useState(false);
    const [triggered, setTriggered] = useState<TriggeredAlertDelivery[]>([]);
    const [page, setPage] = useState<AlertInboxMeta | null>(null);
    const [pageBusy, setPageBusy] = useState(false);
    /** Refresco con bandeja exacta ya pintada y la nueva aún en vuelo:
     *  se conserva la exacta (contadores incluidos) hasta que llegue la
     *  nueva, sin degradar a la muestra del overview. El triaje sigue
     *  disponible sobre la exacta, igual que al paginar: actuar sube
     *  pageSeq, la llegada en vuelo se descarta y la bandeja se relee. */
    const [inboxRefreshing, setInboxRefreshing] = useState(false);
    const [inboxError, setInboxError] = useState(false);
    const pageSeq = useRef(0);
    const pendingPageRead = useRef<{ seq: number; key: string } | null>(null);
    // The confirmed count becomes unknown after triage until a current, fresh inbox verifies it.
    const inboxCountNeedsVerification = useRef(false);
    const failedPage = useRef<{ offset: number; priorityOnly: boolean; query: string } | null>(null);
    const refreshInFlight = useRef(false);
    const [showAllTriggered, setShowAllTriggered] = useState(false);
    /**
     * Búsqueda por ticker compartida por la bandeja de disparadas y la
     * lista de reglas: vivía dentro de AlertsList, así que buscar un
     * valor filtraba las reglas y dejaba la bandeja superior intacta.
     * Arranca del mismo ?q= que la lista ya persistía en la URL.
     */
    const [tickerQuery, setTickerQuery] = useState(() => searchParams.get('q') ?? '');
    // Watchdog del «Calculando el total de la bandeja…»: la lectura de
    // la bandeja tiene presupuesto propio (ALERTS_READ_TIMEOUT_MS) y
    // aborta sola, pero si su llegada se descarta por secuencia o el
    // overview muere con la bandeja en vuelo, pageBusy podía quedarse
    // encendido sin página ni error (re-test 2026-12-20). Pasado el
    // presupuesto con margen, se degrada a error honesto con
    // reintento; una llegada tardía válida sigue aceptándose por
    // onInbox/loadPage y limpia el error.
    useEffect(() => {
        if (!pageBusy || page) return;
        const timer = window.setTimeout(() => {
            if (!activeMount.current) return;
            refreshInFlight.current = false;
            setPageBusy(false);
            setInboxRefreshing(false);
            setInboxError(true);
            if (!failedPage.current) {
                failedPage.current = { offset: 0, priorityOnly: true, query: tickerQuery.trim().toUpperCase() };
            }
        }, ALERTS_READ_TIMEOUT_MS + 5_000);
        return () => window.clearTimeout(timer);
        // tickerQuery se lee al expirar vía el cierre de este render;
        // rearmar por tecla reiniciaría el plazo sin nueva lectura.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [pageBusy, page]);
    const clearTickerQuery = () => {
        setTickerQuery('');
        // Si la lista de reglas no está montada (sin reglas o cargando)
        // su efecto no limpia el ?q=: se quita aquí sin tocar el resto.
        if (typeof window !== 'undefined' && window.location.pathname.endsWith('/alerts')) {
            const params = new URLSearchParams(window.location.search);
            if (params.has('q') || params.has('groups')) {
                params.delete('q');
                // Grupos desplegados del valor buscado: sin búsqueda ya
                // no describen lo que se mira y reaparecían al recargar.
                params.delete('groups');
                const search = params.toString();
                window.history.replaceState(window.history.state, '',
                    `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash}`);
            }
        }
    };
    /** Página prioritaria desplegada entera (15 tarjetas) o plegada a las
     *  primeras: con decenas por revisar, quince tarjetas con botones
     *  abruman antes de decidir la primera. Se repliega al cambiar de
     *  página o de vista. */
    // Desplegada entera también tras recargar (?expanded=1 en la URL,
    // replaceState sin remontaje); sin él, recargar replegaba la página
    // a 5 tarjetas y se perdía lo que estabas revisando.
    const [showAllPageItems, setShowAllPageItems] = useState(
        () => searchParams.get('expanded') === '1',
    );
    const setShowAllPageItemsPersisted = (next: boolean | ((value: boolean) => boolean)) => {
        setShowAllPageItems((value) => {
            const resolved = typeof next === 'function' ? next(value) : next;
            if (typeof window !== 'undefined') {
                const params = new URLSearchParams(window.location.search);
                if (resolved) params.set('expanded', '1');
                else params.delete('expanded');
                const search = params.toString();
                window.history.replaceState(window.history.state, '',
                    `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash}`);
            }
            return resolved;
        });
    };
    // El servidor ya ha aplicado identidad y filtro a la página. El triaje
    // local solo se utiliza en una copia antigua o sin el nuevo contrato.
    // Una muestra o copia antigua tampoco debe abrir el historial entre
    // dos lecturas ni tras un fallo. No inferir un cero de esas muestras.
    // Mientras el total se calcula, la muestra NO bloquea el triaje:
    // reconocer/descartar actúa por id sobre el aviso real, invalida
    // la bandeja en vuelo (pendingInboxInvalidated) y relee la exacta
    // ya triada. Dejar los botones en gris durante todo el cálculo
    // era bloquear la UI sin motivo. Solo bloquea una lectura fallida
    // (muestra posiblemente vieja, con su motivo y reintento) o la
    // copia guardada, cuyos botones ni se pintan.
    const previewOnly = !page && (pageBusy || inboxError || showingCache);
    const triageBlocked = !page && (inboxError || showingCache);
    // Ojo: filter pasa el índice como segundo argumento e isActionable
    // lo leería como reloj (nowMs=0 degrada todo a baja y la muestra
    // quedaba vacía mientras el total se calculaba).
    const distinctTriggered = page ? triggered : dedupeTriggeredAlerts(previewOnly ? triggered.filter((item) => isActionable(item)) : triggered);
    const showInbox = page !== null || (!loading && distinctTriggered.length > 0);
    const searchingTicker = tickerQuery.trim() !== '';
    const normalizedQuery = tickerQuery.trim().toUpperCase();
    // La búsqueda la aplica el servidor a toda la bandeja antes de
    // paginar (efecto con debounce más abajo). Hasta que esa página
    // llega, el filtro local sobre lo cargado es solo un adelanto y
    // se declara «buscando en toda la bandeja», sin dar por cerrado
    // un «sin coincidencias» de la página actual.
    const serverSearchApplied = searchingTicker && page !== null
        && (page.query ?? '') === normalizedQuery;
    const serverSearchPending = searchingTicker && !serverSearchApplied;
    // Con búsqueda se despliega la página/muestra entera antes de
    // filtrar: plegar a lo accionable o a 5 tarjetas escondía
    // coincidencias del valor buscado tras «ver el resto».
    const unfilteredView = page
        ? { visible: triggered, actionableCount: 0, hiddenCount: 0 }
        : triageTriggeredView(distinctTriggered, showAllTriggered || searchingTicker);
    const triggeredView = searchingTicker && !serverSearchApplied
        ? { ...unfilteredView, visible: unfilteredView.visible.filter((item) => matchesTickerQuery(item.ticker, tickerQuery)) }
        : unfilteredView;
    const lastPageKey = useRef<string | null>(null);
    useEffect(() => {
        const key = page ? `${page.offset}:${page.priorityOnly}` : null;
        if (key !== null && lastPageKey.current !== null && key !== lastPageKey.current) {
            setShowAllPageItemsPersisted(false);
        }
        if (key !== null) lastPageKey.current = key;
    }, [page]);
    // Grupos ya ordenados (ámbito de cartera, severidad, peso, fecha): en la vista por
    // revisar se enseñan las 5 primeras tarjetas y el resto de la página
    // queda plegado tras un botón con su conteo. El historial, que el
    // usuario pide expresamente, se enseña entero como hasta ahora.
    const triggeredGroups = groupTriggeredAlerts(triggeredView.visible);
    const collapsePageItems = Boolean(page?.priorityOnly) && !showAllPageItems && !searchingTicker;
    const pageItemBudget = collapsePageItems ? 5 : Number.POSITIVE_INFINITY;
    // Presupuesto derivado sin mutar nada durante el render: lo que queda
    // para cada grupo es el total menos los ítems de los grupos anteriores.
    // Si un grupo se recorta, los siguientes quedan con resto <= 0 y fuera,
    // igual que con el contador decreciente anterior.
    const displayedGroups = triggeredGroups.flatMap((group, groupIndex) => {
        const usedBefore = triggeredGroups
            .slice(0, groupIndex)
            .reduce((sum, previous) => sum + previous.items.length, 0);
        const remaining = pageItemBudget - usedBefore;
        if (remaining <= 0) return [];
        return [{ group, items: group.items.slice(0, remaining) }];
    });
    const hiddenPageItemCount = triggeredView.visible.length
        - displayedGroups.reduce((sum, entry) => sum + entry.items.length, 0);
    // Separación visible de ámbitos: tus posiciones/generales y, agrupados
    // después, los valores fuera de cartera. Solo se rotula cuando la
    // página enseña ambos ámbitos; con uno solo (p. ej. sin posiciones)
    // el rótulo sería ruido o directamente falso.
    const displayedScopes = displayedGroups.map(({ group }) => alertPortfolioScope({
        ...group.items[0], portfolioWeightPct: group.portfolioWeightPct,
    }));
    const showScopeDividers = displayedScopes.includes(0) && displayedScopes.includes(1);
    /** Estado real de los canales (correo, push, Telegram) para el resumen del
     *  formulario y para el aviso de canales activos de la lista. Se carga
     *  al montar (fetchDeliveryChannels deduplica la GET en vuelo) y se
     *  relee en cada apertura de diálogo: el aviso decía
     *  siempre «Canales: En la app» aunque hubiera correo/push activos, y no
     *  decía nada cuando no había ningún canal externo (2026-12-14). */
    const [channelCheck, setChannelCheck] = useState(0);
    const [channelResult, setChannelResult] = useState<{
        check: number;
        data: DeliveryChannelsData | null;
    } | null>(null);
    const [expiredChannelCheck, setExpiredChannelCheck] = useState<number | null>(null);
    const deliverySettled = channelResult?.check === channelCheck;
    const channelsData = deliverySettled ? channelResult.data : null;
    const channelsChecked = (deliverySettled && overviewSettled) || expiredChannelCheck === channelCheck;
    const channelsLoadError = channelsChecked && (channelsData === null || telegram === null);
    // Relee únicamente el estado de canales, sin perder el formulario,
    // reenviar una mutación ni aceptar la respuesta de una apertura anterior.
    const retryChannels = () => setChannelCheck(check => check + 1);
    /** Precio actual comprobado en el diálogo de alta, por símbolo. */
    const [createQuote, setCreateQuote] = useState<{
        symbol: string;
        quote: AlertTickerQuote | null;
        checked: boolean;
    }>({ symbol: '', quote: null, checked: false });
    const openCreateDialog = () => {
        if (!mayMutate()) return;
        // Sin precio de una apertura anterior: cada alta evalúa el suyo.
        setCreateQuote({ symbol: '', quote: null, checked: false });
        setChannelCheck(check => check + 1);
        setOpen(true);
    };
    const [formData, setFormData] = useState<CreateAlertInput>(() => {
        const symbol = searchParams.get('symbol');
        if (!symbol) {
            return { symbol: '', type: defaultAlertType, condition: { operator: '>', value: '' }, severity: DEFAULT_ALERT_SEVERITY };
        }
        const type = searchParams.get('type');
        return {
            symbol: symbol.toUpperCase(),
            type: isAlertType(type) ? type : 'price_above',
            condition: {
                operator: type === 'price_below' || type === 'price_change' ? '<' : '>',
                value: searchParams.get('value') ?? '',
            },
            severity: DEFAULT_ALERT_SEVERITY,
        };
    });
    /** Regla que se esta editando y sus valores en el formulario. */
    const [editing, setEditing] = useState<Alert | null>(null);
    const [editData, setEditData] = useState<CreateAlertInput | null>(null);
    const [saving, setSaving] = useState(false);
    const [editError, setEditError] = useState<string | null>(null);
    const editErrorRef = useRef<HTMLDivElement | null>(null);
    /** Regla cuyo silencio se esta configurando (dialogo de fecha). */
    const [snoozeTarget, setSnoozeTarget] = useState<Alert | null>(null);
    const [snoozeDate, setSnoozeDate] = useState(() => localDateAfter(7));
    /** Regla con un PATCH de silencio/reactivacion en curso. */
    const [snoozing, setSnoozing] = useState<string | null>(null);
    /** Reintentar desde el toast: referencias al ultimo render (fecha elegida y guarda de busy actuales). */
    const snoozeRef = useRef<(expected?: { id: string; until: string }) => Promise<void>>(async () => {});
    const reactivateRef = useRef<(alert: Alert) => Promise<void>>(async () => {});
    /** Alertas disparadas con accion de triaje en curso. Por alerta, no
     *  global: descartar una no debe deshabilitar los botones de las
     *  demás mientras la bandeja se relee (2026-12-15: «no funcionan
     *  botones descartar» con toda la lista en gris tras el toast). */
    const [triaging, setTriaging] = useState<ReadonlySet<number>>(new Set());
    /** Modal de analisis de una alerta disparada. */
    const [analysisTarget, setAnalysisTarget] = useState<TriggeredAlertDelivery | null>(null);
    const [analysisLoading, setAnalysisLoading] = useState(false);
    const [analysisData, setAnalysisData] = useState<AlertAnalysisRead | null>(null);
    const [analysisError, setAnalysisError] = useState<string | null>(null);

    /** Triaje sobre la muestra mientras el total llega: esa bandeja ya no vale. */
    const pendingInboxInvalidated = useRef(false);
    /** Seq cuya bandeja exacta ya llegó por onInbox antes que el overview:
     *  el retorno con la muestra no debe pisarla. */
    const earlyInboxSeq = useRef<number | null>(null);
    const earlyInboxRecent = useRef<TriggeredAlertDelivery[] | null>(null);
    const loadPageRef = useRef<(offset: number, priorityOnly: boolean, afterMutation?: boolean, quiet?: boolean, query?: string) => Promise<void>>(async () => {});
    /** Última búsqueda ya pedida al servidor (la inicial viaja en el
     *  overview): el efecto de búsqueda solo pide cuando cambia. */
    const lastServerQuery = useRef((searchParams.get('q') ?? '').trim().toUpperCase());
    const pagePriorityRef = useRef(true);
    useEffect(() => {
        if (page) pagePriorityRef.current = page.priorityOnly;
    }, [page]);
    const loadAlertsRef = useRef<(background?: boolean) => Promise<void>>(async () => {});
    const rateRetryTimer = useRef<number | null>(null);
    /** Intentos de sondeo de frescura de la página fechada actual. */
    const [stalePollAttempt, setStalePollAttempt] = useState(0);
    const [stalePollTick, setStalePollTick] = useState(0);
    const stalePollKey = useRef<string | null>(null);

    // 429 en la primera carga: un único reintento automático tras la
    // ventana de 60 s (los rechazos cuentan en ella; reintentar antes
    // alarga el bloqueo). Sin esto el usuario veía «Demasiadas
    // peticiones», el badge desaparecía y solo recargar a mano al
    // minuto lo recuperaba (auditoría 2026-12-16 12:08).
    const rateRetryRequest = useRef(0);
    const scheduleRateRetry = () => {
        rateRetryRequest.current = pageSeq.current;
        if (rateRetryTimer.current !== null) return;
        rateRetryTimer.current = window.setTimeout(() => {
            rateRetryTimer.current = null;
            if (!activeMount.current || rateRetryRequest.current !== pageSeq.current) return;
            const target = failedPage.current;
            if (target) void loadPageRef.current(target.offset, target.priorityOnly, false, false, target.query);
            else void loadAlertsRef.current(true);
        }, ALERTS_RATE_RETRY_MS);
    };

    const canAcceptPage = (next: AlertInboxMeta | null) => !inboxCountNeedsVerification.current
        || (next !== null && !next.stale && parseOpenAlertsCount(next.openCount) !== null);
    // A sample or saved copy is not evidence after triage. The request sequence
    // is checked by both readers before they can publish an exact count here.
    const acceptPage = (next: AlertInboxMeta | null, clearBadge = false) => {
        setPage(next);
        if (next && canAcceptPage(next)) {
            inboxCountNeedsVerification.current = false;
            publishInboxCount(next.openCount);
        } else if (clearBadge) publishInboxCount(null);
    };

    // Tras una mutación (alta, edición, silencio, borrado) la recarga va en
    // segundo plano: el spinner desmontaría la lista y el usuario perdería
    // filtro, búsqueda y página que tuviera aplicados.
    const loadAlerts = async (background = false) => {
        // Dos mutaciones solapadas (crear, editar o borrar no tienen guarda
        // como `snoozing`) encadenan dos recargas: sin secuencia, la respuesta
        // más lenta y vieja pisaba la lista hasta la siguiente recarga.
        const seq = ++loadSeq.current;
        const request = ++pageSeq.current;
        failedPage.current = null;
        // La lectura inicial ya incluye la proyección exacta; recuperar el
        // foco mientras está en curso no debe disparar una segunda.
        refreshInFlight.current = true;
        setPageBusy(false);
        setInboxError(false);
        // Primera carga: pinta el último dato bueno guardado (con su fecha)
        // mientras llega el fetch, como la cartera en /inicio
        // (lib/home/use-home-sections.ts). Solo la primera carga lee el
        // memoria: las recargas de fondo tras una mutación no deben
        // resucitar el dato viejo por encima del fresco.
        let cachedShown = staleRef.current;
        // El badge anterior se conserva hasta que la bandeja exacta lo
        // sustituya: borrarlo al montar lo hacía desaparecer durante
        // toda la primera carga (y para siempre si llegaba un 429).
        if (!initialLoadStarted.current && userId) {
            const cached = readCachedAlertsOverview(cache, userId);
            if (cached) {
                cachedShown = true;
                staleRef.current = true;
                setShowingCache(true);
                setOpen(false);
                setEditing(null);
                setSnoozeTarget(null);
                setConfirmAlert(null);
                setAlerts(cached.alerts);
                setTelegram(null);
                setTriggered(cached.recent);
                acceptPage(null);
                setCachedAt(cached.fetchedAt);
            }
        }
        initialLoadStarted.current = true;
        pendingInboxInvalidated.current = false;
        // Bandeja exacta ya pintada: un refresco no la degrada a la
        // muestra del overview mientras la exacta nueva llega. Antes,
        // si el overview (ligero) ganaba a la bandeja (pesada), la
        // página pasaba a null, los contadores desaparecían, salía
        // «Muestra de avisos recientes. Calculando el total…» y al
        // llegar la exacta todo volvía: parpadeo en cada refresco de
        // fondo, y si la bandeja fallaba los contadores se perdían
        // hasta reintentar aunque ya se conocían.
        const hadExactPage = page !== null;
        let inboxArrived = false;
        let overviewThrew = false;
        if (!background) setLoading(!cachedShown);
        setLoadError(null);
        let inboxPending = false;
        let overviewAlerts: Alert[] | null = null;
        try {
            // El total requiere triar el historial completo y tarda: no
            // bloquea reglas, canales ni el triaje de la muestra. La bandeja
            // exacta llega por onInbox y solo entonces se afirma el total.
            const { result, telegramStatus, recent, page: firstPage, inboxError: failed, inboxPending: pending, inboxDelivered } = await fetchAlertsOverview((preview) => {
                if (background || cachedShown || !activeMount.current || seq !== loadSeq.current || (cache && !cache.active())) return;
                setAlerts(preview.result.alerts);
                setTelegram(preview.telegramStatus);
                if (hadExactPage) {
                    // Reglas frescas ya; la bandeja exacta anterior se
                    // queda hasta que llegue la nueva (sin muestra).
                    setPageBusy(true);
                    setInboxRefreshing(true);
                } else {
                    setTriggered(preview.recent);
                    setPage(null);
                    setPageBusy(true);
                }
                setLoading(false);
            }, (arrival) => {
                inboxArrived = true;
                if (!activeMount.current || seq !== loadSeq.current || (cache && !cache.active())) return;
                // Una lectura de página posterior (paginar, triar, sondeo
                // de frescura) ya sustituyó a esta: su respuesta manda y
                // esta llegada tardía no debe resetear la vista a la
                // primera página ni resucitar lo triado.
                if (request !== pageSeq.current) return;
                if ('accessStatus' in arrival) {
                    if (arrival.accessStatus === 429) {
                        // Límite transitorio: se conserva lo pintado y el
                        // badge; el reintento llega tras la ventana.
                        scheduleRateRetry();
                    } else {
                        setCachedAt(null); setAlerts([]); setTriggered([]); acceptPage(null, true); setTelegram(null);
                        if (userId) cache?.remove('alerts', userId);
                    }
                    setLoadError({ message: cardT(arrival.accessStatus === 403
                        ? 'common.states.alertsLoadErrorForbidden'
                        : arrival.accessStatus === 429
                            ? 'common.states.alertsLoadErrorRate'
                            : 'common.states.alertsLoadErrorSession'),
                        cause: arrival.accessStatus === 403 ? 'forbidden' : arrival.accessStatus === 429 ? 'rate' : 'session' });
                } else if (pendingInboxInvalidated.current) {
                    // Se actuó sobre la muestra: releer la bandeja ya triada.
                    pendingInboxInvalidated.current = false;
                    void loadPageRef.current(0, true, true);
                    return;
                } else if ('inboxError' in arrival || !canAcceptPage(arrival.page)) {
                    setInboxError(true);
                    failedPage.current = { offset: 0, priorityOnly: true, query: tickerQuery.trim().toUpperCase() };
                } else {
                    earlyInboxSeq.current = seq;
                    earlyInboxRecent.current = arrival.recent;
                    setTriggered(arrival.recent);
                    acceptPage(arrival.page);
                    setInboxError(false);
                    if (userId && overviewAlerts && arrival.page && !arrival.page.query) {
                        writeCachedAlertsOverview(cache, userId, {
                            alerts: overviewAlerts,
                            recent: arrival.recent.map((item) => ({
                                ...item,
                                deliveries: Object.fromEntries(Object.entries(item.deliveries).map(([key, delivery]) => [key, { status: delivery.status }])),
                            })),
                            fetchedAt: new Date().toISOString(),
                        });
                    }
                }
                refreshInFlight.current = false;
                setPageBusy(false);
                setInboxRefreshing(false);
            }, tickerQuery);
            inboxPending = (pending ?? false) && !inboxDelivered;
            // Una recarga posterior ya aplicó (o aplicará) su respuesta:
            // esta llegó tarde y no debe pisar la lista.
            if (!activeMount.current || seq !== loadSeq.current || (cache && !cache.active())) return;
            if (!result.ok) {
                // Causa resuelta en servidor: solo 'offline' (motor caído
                // o 5xx) conserva la copia guardada con su fecha. Sesión,
                // permiso o límite no son el motor: manda el error y la
                // copia se retira para no enseñar datos de una sesión que
                // ya no vale. La fecha no se resucita desde memoria: si el
                // dato en pantalla es fresco (una mutación posterior a la
                // última lectura), una fecha vieja lo etiquetaría mal; la
                // copia solo se enseña cuando la pintó la primera carga.
                if (result.cause === 'rate') scheduleRateRetry();
                if (result.cause !== 'offline' && result.cause !== 'rate') {
                    setCachedAt(null);
                    setAlerts([]);
                    setTriggered([]);
                    acceptPage(null, true);
                    setTelegram(null);
                    if (userId && (result.cause === 'session' || result.cause === 'forbidden')) cache?.remove('alerts', userId);
                }
                const message = result.cause === 'session'
                    ? cardT('common.states.alertsLoadErrorSession')
                    : result.cause === 'forbidden'
                        ? cardT('common.states.alertsLoadErrorForbidden')
                        : result.cause === 'rate'
                            ? cardT('common.states.alertsLoadErrorRate')
                            : cardT('common.states.alertsLoadError');
                if (inboxPending && hadExactPage) {
                    setPageBusy(true);
                    setInboxRefreshing(true);
                }
                setLoadError({ message, cause: result.cause });
                return;
            }
            staleRef.current = false;
            setShowingCache(false);
            overviewAlerts = result.alerts;
            setTelegram(telegramStatus);
            setAlerts(result.alerts);
            if (request === pageSeq.current) {
                if (inboxDelivered && earlyInboxSeq.current === seq) {
                    // La bandeja exacta ya está pintada; la muestra del
                    // overview no la sustituye ni reabre el total.
                    setPageBusy(false);
                    setInboxRefreshing(false);
                } else if (inboxPending && hadExactPage) {
                    // La exacta anterior se queda (contadores incluidos)
                    // hasta que onInbox traiga la nueva; la muestra del
                    // overview no se pinta ni un instante.
                    setPageBusy(true);
                    setInboxRefreshing(true);
                } else if (canAcceptPage(firstPage ?? null)) {
                    setTriggered(recent);
                    acceptPage(firstPage ?? null);
                    if (inboxPending) setPageBusy(true);
                }
                const unverified = !inboxPending && !inboxDelivered && !canAcceptPage(firstPage ?? null);
                if (failed || unverified) failedPage.current = { offset: 0, priorityOnly: true, query: tickerQuery.trim().toUpperCase() };
                // Con la exacta conservada y la nueva en vuelo, el error
                // anterior no se borra hasta que la bandeja llegue:
                // borrarlo y que luego falle era otro parpadeo del estado.
                if (!(inboxPending && hadExactPage) && !inboxDelivered) {
                    setInboxError(Boolean(failed) || unverified);
                }
            }
            setShowAllTriggered(false);
            setCachedAt(null);
            // Con búsqueda, recent es la página filtrada: guardarla como
            // copia general enseñaría solo ese valor al remontar sin filtro.
            if (userId && !failed && !inboxPending && !tickerQuery.trim()) {
                // Solo el dato real y fresco se guarda; un fallo nunca pisa
                // el último dato bueno.
                const snapshot: CachedAlertsOverview = {
                    alerts: result.alerts,
                    recent: (inboxDelivered && earlyInboxSeq.current === seq && earlyInboxRecent.current
                        ? earlyInboxRecent.current : recent).map((item) => ({
                        ...item,
                        deliveries: Object.fromEntries(Object.entries(item.deliveries).map(([key, delivery]) => [key, { status: delivery.status }])),
                    })),
                    fetchedAt: new Date().toISOString(),
                };
                writeCachedAlertsOverview(cache, userId, snapshot);
            }
        } catch (error) {
            overviewThrew = true;
            if (isNextRedirectError(error)) throw error;
            if (!activeMount.current || seq !== loadSeq.current || (cache && !cache.active())) return;
            setTelegram(null);
            // El fetch lanzó (red o HTTP): solo un 5xx o un fallo de red
            // conserva la copia guardada. Un 401/403/429 es un error de
            // sesión, permiso o límite, no del motor. Como arriba, la fecha
            // no se resucita: solo se retira cuando la causa no es el motor.
            const status = error instanceof Error ? /alerts overview http (\d+)/.exec(error.message)?.[1] : undefined;
            const cacheable = status === undefined || Number(status) >= 500 || status === '429';
            if (status === '429') scheduleRateRetry();
            if (!cacheable) {
                setCachedAt(null);
                setAlerts([]);
                setTriggered([]);
                acceptPage(null, true);
                if (userId && (status === '401' || status === '403')) cache?.remove('alerts', userId);
            }
            // El fallo de CARGA queda en el estado inline con Reintentar;
            // un segundo toast con el mismo fallo era ruido duplicado.
            // Los errores de MUTACIÓN (crear/borrar/revisar) sí conservan
            // su toast: no tienen otro feedback visible.
            if (status === '401') setLoadError({ message: cardT('common.states.alertsLoadErrorSession'), cause: 'session' });
            else if (status === '403') setLoadError({ message: cardT('common.states.alertsLoadErrorForbidden'), cause: 'forbidden' });
            else if (status === '429') setLoadError({ message: cardT('common.states.alertsLoadErrorRate'), cause: 'rate' });
            else setLoadError({ message: cardT('common.states.alertsLoadError'), cause: 'unknown' });
        } finally {
            if (activeMount.current && seq === loadSeq.current) {
                setOverviewSettled(true);
                // Si la bandeja sigue en vuelo, su llegada (onInbox)
                // apaga busy/refreshing; apagarlo aquí porque el
                // overview ya resolvió o falló dejaba la vista como
                // asentada con la exacta aún por llegar.
                if (request === pageSeq.current && (inboxArrived || (!inboxPending && !overviewThrew))) {
                    refreshInFlight.current = false;
                    setPageBusy(false);
                    setInboxRefreshing(false);
                }
                setLoading(false);
            }
        }
    };

    const loadPage = async (
        offset: number, priorityOnly: boolean, afterMutation = false, quiet = false,
        queryOverride?: string,
    ) => {
        const search = (queryOverride ?? tickerQuery).trim().toUpperCase();
        if (!mayMutate()) return;
        const key = `${offset}:${priorityOnly}:${search}`;
        // Mientras se conserva la página confirmada, otra pulsación del
        // mismo botón no debe invalidar la primera lectura. Una mutación
        // exige revalidar incluso el mismo destino, y una vista distinta
        // continúa sustituyendo el resultado por secuencia.
        const pending = pendingPageRead.current;
        if (!afterMutation && !quiet && pending?.seq === pageSeq.current && pending.key === key) return;
        const request = ++pageSeq.current;
        pendingPageRead.current = quiet ? null : { seq: request, key };
        refreshInFlight.current = true;
        // El sondeo de frescura no marca busy: deshabilitar filtros y
        // paginación cada 15 s mientras el motor refresca en fondo
        // convertía el «actualizando…» en una bandeja inutilizable.
        if (!quiet) {
            setPageBusy(true);
            // Recarga pedida a mano (paginación, filtro o reintento de la
            // copia fechada): el sondeo de frescura vuelve a contar desde
            // cero, o tras agotarse el tope la bandeja quedaba fechada
            // para siempre aunque el usuario reintentara.
            setStalePollAttempt(0);
        }
        try {
            const next = await fetchAlertInbox(offset, priorityOnly, undefined, search);
            if (!mayMutate() || request !== pageSeq.current) return;
            if (!canAcceptPage(next.page)) {
                failedPage.current = { offset, priorityOnly, query: search };
                setInboxError(true);
                return;
            }
            setTriggered(next.recent);
            acceptPage(next.page);
            failedPage.current = null;
            setInboxError(false);
        } catch (error) {
            if (!mayMutate() || request !== pageSeq.current) return;
            if (error instanceof Error && error.message === 'alert inbox http 429') {
                // Límite transitorio: la página y el badge anteriores
                // siguen valiendo hasta el reintento tras la ventana.
                failedPage.current = { offset, priorityOnly, query: search };
                setInboxError(true);
                scheduleRateRetry();
                return;
            }
            if (error instanceof Error && /^alert inbox http (401|403)$/.test(error.message)) {
                // Misma política que la carga inicial: no conservar una lectura
                // privada si la sesión dejó de tener acceso.
                setTriggered([]);
                acceptPage(null, true);
                if (userId) cache?.remove('alerts', userId);
                await loadAlerts();
                return;
            }
            // A newer read in another view inherits the unverified count.
            // La campana conserva el último valor bueno (ya descontado
            // al triar): borrarla porque la relectura que recalcula el
            // total falló era el parpadeo/desaparición del contador.
            if (afterMutation || inboxCountNeedsVerification.current) {
                setTriggered([]);
                acceptPage(null);
            }
            failedPage.current = { offset, priorityOnly, query: search };
            setInboxError(true);
        } finally {
            if (pendingPageRead.current?.seq === request) pendingPageRead.current = null;
            if (request === pageSeq.current) {
                refreshInFlight.current = false;
                setInboxRefreshing(false);
                if (activeMount.current) setPageBusy(false);
            }
        }
    };

    useEffect(() => {
        loadPageRef.current = loadPage;
        loadAlertsRef.current = loadAlerts;
        const refresh = () => {
            if (loading || refreshInFlight.current || triaging.size > 0) return;
            // Un 429 tiene su propio reintento tras la ventana de 60 s:
            // pedir antes alarga el bloqueo del motor.
            if (loadError?.cause === 'rate') return;
            // Si el último cambio se guardó pero falló su lectura, la página
            // anterior ya no es válida. Reintentar solo la GET al reconectar.
            const target = failedPage.current ?? page;
            if (target && !loadError && !showingCache) {
                void loadPage(target.offset, target.priorityOnly, false, false, target.query ?? '');
                return;
            }
            // Sin página exacta, enseñando la copia guardada o tras un error
            // de carga (motor caído, sesión, permiso): loadPage no puede
            // recuperar nada (sin objetivo, o mayMutate lo frena con la
            // copia) y la guarda anterior descartaba el tick de 60 s y el
            // evento online de la campana, dejando la bandeja bloqueada
            // hasta recargar a mano. La recarga de fondo conserva lo
            // pintado hasta que el dato fresco llega.
            if (activeMount.current && (cache?.active() ?? true)) void loadAlerts(true);
        };
        const refreshRules = () => {
            if (activeMount.current && (cache?.active() ?? true)) void loadAlerts(true);
        };
        window.addEventListener(ALERT_INBOX_REFRESH, refresh);
        window.addEventListener(ALERT_RULES_REFRESH, refreshRules);
        return () => {
            window.removeEventListener(ALERT_INBOX_REFRESH, refresh);
            window.removeEventListener(ALERT_RULES_REFRESH, refreshRules);
        };
    });

    // Bandeja fechada (page.stale): sondear la misma página en silencio
    // hasta que el refresco en fondo del motor converja. Sin sondeo el
    // «Datos de las HH:MM; actualizando…» quedaba fijo hasta recargar a
    // mano aunque la copia nueva existiera segundos después. Acotado
    // (ALERTS_STALE_POLL_MAX), solo con la pestaña visible y sin pisar
    // un triaje, un error o una recarga en curso; al cambiar de página
    // o dejar de estar fechada el contador se reinicia.
    useEffect(() => {
        const key = page?.stale ? `${page.offset}:${page.priorityOnly}:${page.query ?? ''}` : null;
        if (key !== stalePollKey.current) {
            stalePollKey.current = key;
            // Reiniciar el contador re-ejecuta el efecto; si ya era 0
            // se sigue y se programa el primer sondeo en esta pasada.
            if (stalePollAttempt !== 0) { setStalePollAttempt(0); return; }
        }
        if (!key || !page || pageBusy || inboxError || loadError || loading
            || showingCache || triaging.size > 0 || refreshInFlight.current
            || stalePollAttempt >= ALERTS_STALE_POLL_MAX) return;
        const { offset, priorityOnly, query } = page;
        let onVisible: (() => void) | null = null;
        const timer = window.setTimeout(() => {
            if (!activeMount.current) return;
            if (document.visibilityState === 'hidden') {
                // No gastar intentos con la pestaña oculta: al volver a
                // verse se reprograma el sondeo sin contar intento.
                onVisible = () => setStalePollTick((tick) => tick + 1);
                document.addEventListener('visibilitychange', onVisible, { once: true });
                return;
            }
            setStalePollAttempt((attempt) => attempt + 1);
            void loadPageRef.current(offset, priorityOnly, false, true, query ?? '');
        }, ALERTS_STALE_POLL_MS);
        return () => {
            window.clearTimeout(timer);
            if (onVisible) document.removeEventListener('visibilitychange', onVisible);
        };
        // loadPageRef es estable por ref; el resto son las guardas.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [page, pageBusy, inboxError, loadError, loading, showingCache, triaging, stalePollAttempt, stalePollTick]);

    // Buscador de la bandeja en servidor: al cambiar el ticker se pide
    // la primera página filtrada de TODA la bandeja (debounce para no
    // pedir por tecla; la secuencia de loadPage descarta respuestas
    // tardías si se sigue tecleando). Quitar la búsqueda vuelve a la
    // página sin filtrar de la misma vista (prioridad/historial).
    useEffect(() => {
        const normalized = tickerQuery.trim().toUpperCase();
        if (normalized === lastServerQuery.current) return;
        const timer = window.setTimeout(() => {
            lastServerQuery.current = normalized;
            void loadPageRef.current(0, pagePriorityRef.current, false, false, normalized);
        }, 350);
        return () => window.clearTimeout(timer);
    }, [tickerQuery]);

    useEffect(() => {
        // Carga inicial tras montar: el setState de loadAlerts no es síncrono
        // dentro del efecto.
        let mounted = true;
        activeMount.current = true;
        queueMicrotask(() => {
            if (!mounted) return;
            setReady(true);
            void loadAlerts();
        });
        return () => {
            mounted = false; activeMount.current = false;
            if (rateRetryTimer.current !== null) window.clearTimeout(rateRetryTimer.current);
            rateRetryTimer.current = null;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        if (createError) createErrorRef.current?.focus();
    }, [createError]);

    useEffect(() => {
        if (editError) editErrorRef.current?.focus();
    }, [editError]);

    useEffect(() => {
        if (showingCache) return;
        // Every opening observes the current GET, even if it was started by
        // another dialog. Cleaning up one observer cannot strand the next.
        let finished = false;
        const settle = (data: DeliveryChannelsData | null) => {
            if (finished) return;
            finished = true;
            setChannelResult({ check: channelCheck, data });
        };
        const timeout = window.setTimeout(() => {
            // One deadline covers both reads. Either one can still be
            // pending even after the other delivered its result.
            settle(null);
            setExpiredChannelCheck(channelCheck);
        }, 10_000);
        void fetchDeliveryChannels().then(settle, () => settle(null));
        return () => { finished = true; window.clearTimeout(timeout); };
    }, [channelCheck, showingCache]);

    /**
     * Valida y normaliza el formulario, con las mismas reglas que la server
     * action. Devuelve null cuando ya se avisó al usuario.
     *
     * Sin este filtro, un símbolo largo o con caracteres raros llegaba a la
     * server action, que lanza ValidationError: POST /alerts 500 y, en
     * producción, un error genérico en inglés en vez de este aviso
     * (agent-qa 28/10).
     */
    const buildAlertInput = (data: CreateAlertInput): CreateAlertInput | null => {
        if (!ALERT_SYMBOL_PATTERN.test(data.symbol.trim().toUpperCase())) {
            toast.error(ti('alerts.errors.invalidSymbol'));
            return null;
        }
        const isValueless = data.type === 'news' || data.type === 'earnings';
        const parsed = parseLocalizedNumberDetailed(String(data.condition.value), locale);
        if (!isValueless && !parsed.ok) {
            // El umbral ambiguo («1,234») se rechaza enseñando el formato,
            // como en transacciones/tesis/screener: el mensaje genérico no
            // le dice al usuario qué corregir.
            toast.error(parsed.error === 'ambiguous'
                ? ti('alerts.errors.ambiguousNumber')
                : ti('alerts.errors.invalidNumber'));
            return null;
        }
        const parsedValue = parsed.ok ? parsed.value : null;
        if ((data.type === 'price_above' || data.type === 'price_below') && (parsedValue === null || parsedValue <= 0)) {
            toast.error(ti('alerts.errors.pricePositive'));
            return null;
        }
        return {
            ...data,
            symbol: data.symbol.trim().toUpperCase(),
            condition: {
                ...data.condition,
                // Cinturón y tirantes: aunque el select de tipo ya sincroniza
                // la dirección, el alta y la edición derivan el operador del
                // tipo para que un estado viejo (deep-link, HMR) nunca guarde
                // la alerta al revés de lo que anuncia su etiqueta.
                operator:
                    data.type === 'price_above'
                        ? '>'
                        : data.type === 'price_below'
                          ? '<'
                          : data.condition.operator,
                value: isValueless ? data.condition.value : (parsedValue as number),
            },
        };
    };

    const channelProfiles = channelsChecked && !showingCache
        ? ruleChannelSummaries(alerts, telegram, channelsData)
        : [];
    const createChannelSummary = summarizeAlertChannels(telegram, channelsData, formData.type);
    const createSummary = createChannelSummary.typeOnlyApp || (channelsChecked && channelsData !== null) ? createChannelSummary : null;
    const createAllOff = !createChannelSummary.typeOnlyApp && channelsData !== null &&
        createChannelSummary.allKnown && !createChannelSummary.hasActiveOutbound;
    // Sin canal externo activo (o sin poder comprobarlo) el alta NO se
    // bloquea: «en la app» siempre entrega —el disparo queda en la
    // bandeja— igual que ya pasaba con noticias/resultados (solo en la
    // app por diseño). Bloquear dejaba «Crear alerta» deshabilitado sin
    // salida para quien no tiene push/correo/Telegram configurados,
    // aunque la alerta en la app es válida y útil. El resumen sigue
    // diciendo con honestidad que ningún aviso externo llegará y enlaza
    // a Canales de entrega para activarlo; eso es accionable, no un muro.
    const channelsUnknown = channelsChecked && channelsData === null;
    const editChannelSummary = editData ? summarizeAlertChannels(telegram, channelsData, editData.type) : null;
    const editSummary = editChannelSummary && (editChannelSummary.typeOnlyApp || (channelsChecked && channelsData !== null)) ? editChannelSummary : null;

    // Una alerta de precio no se crea a ciegas: sin precio actual
    // evaluado para el símbolo no hay forma de saber si el umbral ya se
    // cumple o queda a un 1 % o a un 90 %. Noticias/resultados no
    // comparan un precio y no se bloquean por esto. La edición tampoco:
    // la regla ya existe y bloquearla por una cotización caída la
    // dejaría intocable.
    const createNeedsQuote = formData.type === 'price_above'
        || formData.type === 'price_below' || formData.type === 'price_change';
    const createSymbol = formData.symbol.trim().toUpperCase();
    const createQuoteForSymbol = createQuote.symbol === createSymbol ? createQuote : null;
    const createQuoteMissing = createNeedsQuote
        && ALERT_SYMBOL_PATTERN.test(createSymbol)
        && Boolean(createQuoteForSymbol?.checked)
        && !createQuoteForSymbol?.quote;

    const handleCreateAlert = async () => {
        if (!mayMutate()) return;
        if (creating) return;
        setCreateError(null);
        try {
            const input = buildAlertInput(formData);
            if (!input) return;
            // Antes de esperar nada (cotización incluida): dos clics
            // no pueden colarse mientras se evalúa el precio.
            setCreating(true);
            if (createNeedsQuote) {
                // Clic antes de que la cotización del diálogo resuelva
                // (deep-link, tecleo rápido): se evalúa el precio ahora
                // y solo se crea si hay uno. Si el diálogo ya comprobó
                // que no hay precio, no se reintenta en silencio: el
                // botón está deshabilitado y el reintento es visible.
                let quote = createQuoteForSymbol?.quote ?? null;
                if (!quote && !createQuoteForSymbol?.checked) {
                    const fetchQuote = optionalAction(() => getAlertTickerQuote);
                    quote = fetchQuote ? await fetchQuote(input.symbol).catch(() => null) : null;
                }
                if (!quote) {
                    toast.error(ti('alerts.form.priceQuoteRequired'));
                    return;
                }
            }
            const result = await createAlertResult({
                ...input,
            });
            if (!result.ok) {
                // Rechazo de negocio (símbolo inexistente, duplicada): su
                // mensaje, sin «reintenta» ni cerrar el diálogo.
                if (result.cause === 'duplicate') toast.info(result.message);
                else toast.error(result.message);
                return;
            }
            toast.success(ti('alerts.toast.created'));

            setOpen(false);
            setFormData({
                symbol: '',
                type: 'price_above',
                condition: {
                    operator: '>',
                    value: '',
                },
                severity: DEFAULT_ALERT_SEVERITY,
            });
            loadAlerts(true);
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            if (classifyError(error) === 'offline') {
                // Superficie inline: el reintento debe ser alcanzable con
                // teclado y no puede cerrar el diálogo al pulsarse.
                setCreateError(getFriendlyErrorMessage(error, { locale }));
            } else {
                showErrorToast(error, {
                    duplicateMessage: ti('alerts.errors.duplicate'),
                });
            }
        } finally {
            setCreating(false);
        }
    };

    /** Abre el diálogo de edición con los valores actuales de la regla. */
    const openEdit = (alert: Alert) => {
        if (!mayMutate()) return;
        setEditError(null);
        setEditData({ symbol: alert.symbol, type: alert.type, condition: { ...alert.condition }, severity: normalizeAlertSeverity(alert.severity) });
        setChannelCheck(check => check + 1);
        setEditing(alert);
    };

    const handleUpdateAlert = async () => {
        if (!mayMutate()) return;
        if (saving || !editing || !editData) return;
        setEditError(null);
        const input = buildAlertInput(editData);
        if (!input) return;
        setSaving(true);
        try {
            await updateAlert(editing._id, input);
            setEditing(null);
            setEditData(null);
            await loadAlerts(true);
            toast.success(ti('alerts.toast.updated'));
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            // Inline: el toast cae bajo el modal y el mensaje del motor
            // («El operador no coincide…») es lo que hay que corregir.
            setEditError(getFriendlyErrorMessage(error, { locale }));
        } finally {
            setSaving(false);
        }
    };

    /** Silencia la regla hasta el final del día elegido (o la reactiva). */
    const handleSnooze = async (expected?: { id: string; until: string }) => {
        if (!mayMutate()) return;
        if (!snoozeTarget || snoozing) return;
        const until = endOfLocalDay(snoozeDate);
        if (expected && (snoozeTarget._id !== expected.id || until !== expected.until)) return;
        if (!until || Date.parse(until) <= Date.now()) {
            toast.error(ti('alerts.snooze.invalid'));
            return;
        }
        setSnoozing(snoozeTarget._id);
        try {
            await setAlertSnooze(snoozeTarget._id, until);
            await loadAlerts(true);
            setSnoozeTarget(null);
            toast.success(ti('alerts.toast.snoozed', { date: f.formatUserDate(snoozeDate) }));
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            const expected = { id: snoozeTarget._id, until };
            showErrorToast(error, { onRetry: () => void snoozeRef.current(expected) });
        } finally {
            setSnoozing(null);
        }
    };

    const handleReactivate = async (alert: Alert) => {
        if (!mayMutate()) return;
        if (snoozing) return;
        setSnoozing(alert._id);
        try {
            await setAlertSnooze(alert._id, null);
            await loadAlerts(true);
            toast.success(ti('alerts.toast.reactivated'));
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            showErrorToast(error, { onRetry: () => void reactivateRef.current(alert) });
        } finally {
            setSnoozing(null);
        }
    };
    useEffect(() => {
        snoozeRef.current = handleSnooze;
        reactivateRef.current = handleReactivate;
    });

    const deleteRef = useRef<(id: string) => Promise<void>>(async () => {});
    const handleDeleteAlert = async (alertId: string) => {
        if (!mayMutate()) return;
        const alert = alerts.find(item => item._id === alertId);
        if (!alert) return;
        setDeleting(alertId);
        try {
            await deleteAlert(alertId);
            await loadAlerts(true);
            toast.success(ti('alerts.toast.deleted'));
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            showErrorToast(error, {
                onRetry: () => deleteRef.current(alertId),
            });
        } finally {
            setDeleting(null);
        }
    };

    useEffect(() => { deleteRef.current = handleDeleteAlert; });

    /**
     * Acciones en lote (A13-F2a): una a una contra la misma acción que el
     * borrado/pausa individual (no hay endpoint de lote en el motor), con
     * una sola recarga y un solo toast al final. La pausa en lote usa el
     * mismo plazo por defecto que el diálogo individual (7 días, fin de
     * día local): sin diálogo por regla, porque con 50 por página el
     * diálogo por cada una anularía el lote.
     */
    const bulkSnoozeRef = useRef<(targets: Alert[]) => Promise<void>>(async () => {});
    const bulkDeleteRef = useRef<(targets: Alert[]) => Promise<void>>(async () => {});
    const handleBulkSnooze = async (targets: Alert[]) => {
        if (!mayMutate() || targets.length === 0 || bulkWorking) return;
        const until = endOfLocalDay(localDateAfter(7));
        if (!until) return;
        setBulkWorking(true);
        setBulkProgress({ done: 0, total: targets.length });
        try {
            const result = await runBulk(targets, (target) => setAlertSnooze(target._id, until), {
                onProgress: (done, total) => setBulkProgress({ done, total }),
                shouldRethrow: isNextRedirectError,
            });
            await loadAlerts(true);
            if (result.failed.length === 0) {
                toast.success(ti(targets.length === 1 ? 'alerts.toast.bulkSnoozedOne' : 'alerts.toast.bulkSnoozed', { count: targets.length, date: f.formatUserDate(localDateAfter(7)) }));
            } else {
                // Parcial honesto (unión #8095+#8098): aviso si algo se hizo,
                // error si falló todo; conteos, fecha, causa del primer fallo
                // y reintento solo de las fallidas, nunca del lote entero.
                const announce = result.done.length > 0 ? toast.warning : toast.error;
                announce(ti(result.failed.length === 1 ? 'alerts.toast.bulkPartialSnoozedFailedOne' : 'alerts.toast.bulkPartialSnoozed', { done: result.done.length, total: targets.length, failed: result.failed.length, date: f.formatUserDate(localDateAfter(7)) }), {
                    description: getFriendlyErrorMessage(result.firstError, { locale }),
                    action: { label: ti('common.actions.retry'), onClick: () => void bulkSnoozeRef.current(result.failed) },
                });
            }
        } finally {
            setBulkWorking(false);
            setBulkProgress(null);
        }
    };
    const handleBulkDelete = async (targets: Alert[]) => {
        if (!mayMutate() || targets.length === 0 || bulkWorking) return;
        setBulkWorking(true);
        setBulkProgress({ done: 0, total: targets.length });
        try {
            const result = await runBulk(targets, (target) => deleteAlert(target._id), {
                onProgress: (done, total) => setBulkProgress({ done, total }),
                shouldRethrow: isNextRedirectError,
            });
            await loadAlerts(true);
            if (result.failed.length === 0) {
                toast.success(ti(targets.length === 1 ? 'alerts.toast.bulkDeletedOne' : 'alerts.toast.bulkDeleted', { count: targets.length }));
            } else {
                const announce = result.done.length > 0 ? toast.warning : toast.error;
                announce(ti(result.failed.length === 1 ? 'alerts.toast.bulkPartialDeletedFailedOne' : 'alerts.toast.bulkPartialDeleted', { done: result.done.length, total: targets.length, failed: result.failed.length }), {
                    description: getFriendlyErrorMessage(result.firstError, { locale }),
                    action: { label: ti('common.actions.retry'), onClick: () => void bulkDeleteRef.current(result.failed) },
                });
            }
        } finally {
            setBulkWorking(false);
            setBulkProgress(null);
        }
    };
    useEffect(() => {
        bulkSnoozeRef.current = handleBulkSnooze;
        bulkDeleteRef.current = handleBulkDelete;
    });

    const handleTriage = async (item: TriggeredAlertDelivery, action: 'acknowledge' | 'resolve') => {
        // Con el total aún calculando el triaje sí actúa: la mutación
        // va por id, la bandeja en vuelo se invalida y al terminar se
        // relee la exacta. Solo una lectura fallida o la copia
        // guardada (triageBlocked) lo impiden, con motivo visible.
        if (!mayMutate() || triageBlocked) return;
        const actFn = optionalAction(() => actOnTriggeredAlert);
        if (triaging.has(item.id) || !actFn) return;
        if (pageBusy && !page) pendingInboxInvalidated.current = true;
        setTriaging((prev) => new Set(prev).add(item.id));
        try {
            const updated = await actFn(item.id, action);
            if (!mayMutate()) return;
            if (userId) cache?.remove('alerts', userId);
            // En la bandeja abierta el hecho sale ya de la lista: esperar
            // a la relectura dejaba la tarjeta descartada en pantalla y
            // todos los botones deshabilitados hasta que el triaje del
            // historial entero respondía. Fuera de la bandeja (muestra o
            // historial) se conserva con su estado nuevo.
            setTriggered((prev) => page || previewOnly
                ? prev.filter((row) => row.id !== item.id)
                : prev.map((row) => (row.id === item.id ? { ...row, status: updated.status } : row)));
            // La campana baja ya con el mismo descuento local que el
            // cuerpo, sin desaparecer mientras la relectura recalcula
            // el total exacto (publicar null la borraba hasta que esa
            // lectura, lenta, respondía). La relectura sigue siendo la
            // autoridad y pisa este ajuste, también si cambia de vista.
            if (page && item.status === 'open') {
                inboxCountNeedsVerification.current = true;
                // Un caducado ya estaba fuera del conteo abierto: descontarlo
                // otra vez dejaba la campana por debajo del total real.
                const nextCount = item.staleNoise
                    ? page.openCount
                    : decrementOpenCount(page.openCount, displaySeverity(item));
                publishInboxCount(nextCount);
                setPage((prev) => {
                    if (!prev) return prev;
                    return {
                        ...prev,
                        openCount: item.staleNoise
                            ? prev.openCount
                            : decrementOpenCount(prev.openCount, displaySeverity(item)),
                        // La vista filtrada pierde este hecho ya, sin
                        // esperar a la relectura; en historial el hecho
                        // sigue contando y filteredTotal no baja.
                        ...(prev.priorityOnly && typeof prev.filteredTotal === 'number'
                            ? { filteredTotal: Math.max(0, prev.filteredTotal - 1) }
                            : {}),
                    };
                });
            } else if (!page && item.status === 'open') {
                // Triaje sobre la muestra (total aún calculando): sin
                // página exacta no hay descuento que publicar, así que
                // la campana conserva su último valor bueno hasta que
                // la bandeja exacta releída lo confirme; publicar null
                // la hacía desaparecer durante todo el recálculo.
                inboxCountNeedsVerification.current = true;
            }
            toast.success(
                action === 'acknowledge'
                    ? ti('alerts.triggered.actionSuccessAcknowledge')
                    : ti('alerts.triggered.actionSuccessResolve'),
            );
            // Relectura en segundo plano, sin retener el triaje: su
            // secuencia (pageSeq) descarta respuestas viejas si el
            // usuario sigue descartando mientras llega. Sin página
            // exacta (total calculando) se pide ya la primera: manda
            // sobre la llegada inicial, que aún traería el aviso
            // recién triado.
            if (page) void loadPage(page.offset, page.priorityOnly, true);
            else if (previewOnly) void loadPage(0, true, true);
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            toast.error(ti('alerts.triggered.actionError'));
        } finally {
            setTriaging((prev) => {
                const next = new Set(prev);
                next.delete(item.id);
                return next;
            });
        }
    };

    const handleViewAnalysis = async (item: TriggeredAlertDelivery) => {
        setAnalysisTarget(item);
        setAnalysisData(null);
        setAnalysisError(null);
        const analysisFn = optionalAction(() => getAlertAnalysis);
        if (!analysisFn) {
            setAnalysisLoading(false);
            return;
        }
        setAnalysisLoading(true);
        try {
            const data = await analysisFn(item.id);
            setAnalysisData(data);
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            setAnalysisError(ti('alerts.triggered.analysisError'));
        } finally {
            setAnalysisLoading(false);
        }
    };

    const getAlertLabel = (alert: Alert) => {
        const symbol = alert.symbol;
        const type = alert.type;
        const operator = alert.condition.operator;
        if (type === 'price_above' || type === 'price_below' || type === 'price_change') {
            // Mismo umbral que en Inicio: ≈ solo cuando se redondea. La regla
            // conserva el valor exacto, sin divisa. Aquí agrupamos también miles de cuatro cifras.
            const threshold = formatAlertThreshold(alert.condition.value, locale, 'always');
            if (threshold === null) return ti('alerts.labels.simple', { symbol, type: alertTypeLabels[type] });
            if (type === 'price_change') {
                const direction = operator === '>' ? ti('alerts.labels.changeUp')
                    : operator === '<' ? ti('alerts.labels.changeDown') : operator;
                return ti('alerts.labels.priceChange', { symbol, direction, threshold });
            }
            return ti('alerts.labels.price', { symbol, type: alertTypeLabels[type], threshold });
        }
        if (type === 'news' || type === 'earnings') {
            return ti('alerts.labels.simple', { symbol, type: alertTypeLabels[type] });
        }
        // Reglas que no son de precio ni de noticia (p. ej. invalidación de tesis):
        // el nombre guardado de la regla ya dice qué vigila.
        const ruleName = alert.name?.trim();
        if (ruleName) return ruleName;
        return ti('alerts.labels.simple', { symbol, type: ti('alerts.labels.fallback') });
    };

    const renderAlertDetail = (alert: Alert) => {
        const priceView = alertPriceView(alert);
        const skipNote = alertSkipNote(alert.lastResultStatus, ti, {
            date: alert.lastCloseDate ? f.formatUserDate(alert.lastCloseDate) : null,
        });
        // last_value es la observación usada por el motor, no una cotización
        // en vivo: para price_change ya viene expresada en porcentaje.
        const change = alert.type === 'price_change';
        const isPriceRule = alert.ruleType !== 'thesis_invalidation' &&
            (alert.type === 'price_above' || alert.type === 'price_below' || change);
        let observed = cardT('common.na');
        let distance = observed;
        if (priceView) {
            const { value, distance: gap } = priceView;
            if (change) {
                observed = f.formatNumber(value / 100, { style: 'percent', ...observationPrecision(value) });
                distance = f.formatNumber(gap, observationPrecision(gap));
            } else {
                observed = f.formatNumber(value, observationPrecision(value));
                // Cerca del umbral, 100,01 frente a 100 no es una coincidencia.
                distance = gap > 0 && gap < 0.05
                    ? f.formatNumber(gap / 100, { style: 'percent', maximumSignificantDigits: 2 })
                    : f.formatPercent(gap, { fromRatio: false, digits: 1 });
            }
        }

        // Una invalidación de tesis no compara un precio: se muestra su umbral en
        // vez de «Precio evaluado: N/D». Los decimales dependen de la métrica:
        // un precio va a 2 decimales («precio > 3,19591436» se veía sin
        // redondear en /alerts; verificado en vivo 2026-12-11); una métrica
        // financiera conserva hasta 8 («ROIC < 0,075» no se puede redondear
        // a 2 sin mentir); sin métrica conocida se mantiene el tope de 4.
        // El valor puede llegar como cadena: se coerciona a número antes de
        // formatear, en vez de pintar la cadena tal cual.
        const thresholdValue = alert.condition.value;
        const thresholdNumber =
            typeof thresholdValue === 'number'
                ? thresholdValue
                : Number(String(thresholdValue ?? '').trim().replace(',', '.'));
        const thresholdMaxDigits =
            alert.targetMetric === 'precio'
                ? 2
                : alert.targetMetric?.startsWith('metrica:')
                  ? 8
                  : 4;
        const thresholdText =
            alert.ruleType === 'thesis_invalidation' && thresholdValue !== '' && thresholdValue != null
                ? `${alert.condition.operator} ${
                      Number.isFinite(thresholdNumber)
                          ? f.formatNumber(thresholdNumber, { maximumFractionDigits: thresholdMaxDigits })
                          : thresholdValue
                  }`
                : null;
        return (
            <div className="min-w-0">
                                {isPriceRule ? (
                                    <p className="mt-1 text-base text-gray-300 tabular-nums">
                                        {change ? ti('alerts.list.evaluatedChange') : ti('alerts.list.evaluatedPrice')}:{' '}
                                        {observed}
                                        {priceView
                                            ? alert.lastCloseDate
                                                ? ` · ${ti('alerts.list.closeOf', { date: f.formatUserDate(alert.lastCloseDate) })}`
                                                : ` · ${ti('alerts.list.closeUnknown')}`
                                            : null}
                                        {priceView && alert.lastPriceBasis
                                            ? ` · ${ti(alert.lastPriceBasis === 'official_close' ? 'alerts.list.officialClose' : 'alerts.list.spotQuote')}${alert.lastPriceSource ? ` (${ti('alerts.list.seriesSource', { source: alert.lastPriceSource })})` : ''}`
                                            : null}
                                        {' · '}
                                        {change ? ti('alerts.list.distancePoints') : ti('alerts.list.distance')}: {distance}
                                    </p>
                                ) : thresholdText ? (
                                    <p className="mt-1 text-base text-gray-300 tabular-nums">
                                        {ti('alerts.view.invalidationThreshold', { threshold: thresholdText })}
                                        {alert.targetDescription ? ` · ${alert.targetDescription}` : null}
                                    </p>
                                ) : null}
                                <details className="mt-1">
                                    <summary className="flex min-h-11 cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 [&::-webkit-details-marker]:hidden">
                                        <p className="inline-flex items-center gap-1 text-sm text-gray-400">
                                        <History aria-hidden="true" className="h-3.5 w-3.5" />
                                        {alert.lastTriggered
                                            ? ti('alerts.list.lastTriggered', { date: f.formatUserDateTime(alert.lastTriggered) })
                                            : cardT('common.states.neverTriggered')}
                                    </p>
                                        <span className="text-sm text-gray-400" data-testid="alert-rule-severity">
                                            {ti('alerts.form.severity')}: {ti(normalizeAlertSeverity(alert.severity) === 'critical'
                                                ? 'alerts.triggered.groupSeverityCritical'
                                                : normalizeAlertSeverity(alert.severity) === 'high'
                                                  ? 'alerts.triggered.groupSeverityHigh'
                                                  : normalizeAlertSeverity(alert.severity) === 'medium'
                                                    ? 'alerts.triggered.groupSeverityMedium'
                                                    : 'alerts.triggered.groupSeverityLow')}
                                        </span>
                                        {skipNote ? <span className="text-sm text-gray-400">{skipNote}</span> : null}
                                    </summary>
                                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pb-1">
                                        <p className="text-sm text-gray-400">
                                        {ti('alerts.list.createdAt', { date: f.formatDate(alert.createdAt) })}
                                    </p>
                                        <p className="inline-flex items-center gap-1 text-sm text-gray-400" title={ti('alerts.list.channelsTitle', { channels: (alert.channels.map((c) => etiquetaCanal(c, ti)).join(', ') || etiquetaCanal('in_app', ti)), count: String(alert.triggerCount) })}>
                                        <Send aria-hidden="true" className="h-3.5 w-3.5" />
                                        {alert.lastEvaluatedAt
                                            ? ti(alert.triggerCount === 1 ? 'alerts.list.motorEvaluatedOne' : 'alerts.list.motorEvaluated', { date: f.formatUserDateTime(alert.lastEvaluatedAt), count: String(alert.triggerCount), channels: (alert.channels.map((c) => etiquetaCanal(c, ti)).join(', ') || etiquetaCanal('in_app', ti)) })
                                            : ti('alerts.list.motorPending')}
                                    </p>
                                    </div>
                                </details>
                                {alert.symbol ? (
                                        <Link
                                            href={researchHref(alert.symbol)}
                                            className="inline-flex min-h-[44px] items-center px-2 py-2 text-sm text-teal-300 hover:text-teal-300 sm:min-h-0 sm:p-0"
                                        >
                                            {ti('alerts.list.viewResearch')}
                                        </Link>
                                    ) : null}
            </div>
        );
    };

    /** Cierra el diálogo y va al panel «Canales de entrega» de Ajustes. */
    const goToChannels = () => {
        setOpen(false);
        setEditing(null);
        setEditData(null);
        window.location.href = '/settings/conexiones#canales-entrega';
    };

    // Un aviso por lista, solo con canales ACTIVOS. Los permisos de
    // precio y tesis son independientes; un fallo parcial tampoco
    // desactiva los canales que sí se comprobaron. Sin ningún canal
    // externo conectado no se anuncia nada en la bandeja: correo/
    // Telegram sin conectar era una línea de ruido permanente sobre lo
    // por revisar, y su detalle (vincular/activar) vive en Ajustes >
    // Conexiones, enlazado desde la cabecera y desde el formulario.
    const outbound = ['telegram', 'email', 'push'] as const;
    const showChannels = channelProfiles.some(({ summary }) => summary.hasActiveOutbound);
    const channelsNotice = showChannels ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-gray-700/50 pb-2 text-sm text-gray-300" data-testid="alerts-channels-once">
            {channelProfiles.map(({ event, scoped, summary }) => {
                const label = event === 'thesis_broken' ? ti('alerts.view.filterThesis')
                    : scoped ? ti('alerts.triggered.groupFamily.price') : ti('alerts.channels.label');
                const active = outbound.filter(channel => summary[channel].state === 'on');
                const unknown = outbound.filter(channel => summary[channel].state === 'unknown');
                return (
                    <span key={event}>
                        {label}: {['in_app', ...active].map(channel => etiquetaCanal(channel, ti)).join(' · ')}
                        {unknown.length > 0 && (
                            <span className="text-gray-400"> ({ti('alerts.deliveryChannels.statusError')}: {unknown.map(channel => etiquetaCanal(channel, ti)).join(' · ')})</span>
                        )}
                    </span>
                );
            })}
            <Link href="/settings/conexiones#canales-entrega" className="inline-flex min-h-[44px] items-center text-teal-400 hover:underline sm:min-h-0">
                {ti('alerts.form.goToChannels')}
            </Link>
        </p>
    ) : null;
    return (
        <>
        <Card className="p-3 sm:p-6">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 sm:mb-4">
                <div className="flex items-center gap-3">
                    <Bell aria-hidden="true" className="hidden size-5 shrink-0 text-teal-400 min-[375px]:block" />
                    <h2 className="text-base font-semibold text-gray-100">{ti('alerts.manager.title')}</h2>
                </div>
                {!ready || showingCache ? (
                    <span id="alerts-new-disabled-reason" role="status" className="text-sm text-gray-400">
                        {ti(showingCache ? 'alerts.newDisabledCached' : 'alerts.newDisabledLoading')}
                    </span>
                ) : null}
                <Dialog open={!showingCache && open} onOpenChange={(next) => {
                        if (next) openCreateDialog();
                        else { setOpen(false); setCreateError(null); }
                    }}>
                    <DialogTrigger asChild>
                        <Button size="sm" disabled={!ready || showingCache}
                            aria-describedby={!ready || showingCache ? 'alerts-new-disabled-reason' : undefined}
                            title={!ready || showingCache ? ti(showingCache ? 'alerts.newDisabledCached' : 'alerts.newDisabledLoading') : undefined}
                            className="gap-2 min-h-[44px] px-4 text-sm sm:min-h-11">
                            <Plus aria-hidden="true" className="h-4 w-4" />
                            {ti('alerts.new')}
                        </Button>
                    </DialogTrigger>
                    <DialogContent
                        className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-md"
                        onEscapeKeyDown={() => { setOpen(false); setCreateError(null); }}
                    >
                        <DialogHeader>
                            <DialogTitle className="text-gray-100">{ti('alerts.create')}</DialogTitle>
                            <DialogDescription className="text-gray-400">
                                {ti('alerts.dialog.description')}
                            </DialogDescription>
                        </DialogHeader>
                        <div className="space-y-4 mt-4">
                            <AlertFormFields
                                ids={{ symbol: 'symbol', type: 'type', operator: 'operator', value: 'value', severity: 'severity' }}
                                value={formData}
                                onChange={setFormData}
                                onQuoteChange={(symbol, quote, checked) => setCreateQuote((prev) => (
                                    prev.symbol === symbol && prev.quote === quote && prev.checked === checked
                                        ? prev
                                        : { symbol, quote, checked }
                                ))}
                            />
                            <AlertChannelSummary
                                id="alerts-create-channel-summary"
                                summary={createSummary}
                                loadError={channelsLoadError}
                                alertType={formData.type}
                                warnNoChannel={createAllOff}
                                onGoToChannels={goToChannels}
                                onRetryChannels={retryChannels}
                            />
                            {createError ? (
                                <div
                                    ref={createErrorRef}
                                    role="alert"
                                    tabIndex={-1}
                                    className="rounded-md border border-gray-600/40 bg-gray-500/10 p-3 text-sm text-gray-300 outline-none"
                                >
                                    <p>{createError}</p>
                                    <Button
                                        type="button"
                                        size="sm"
                                        variant="outline"
                                        onClick={handleCreateAlert}
                                        disabled={creating}
                                        title={creating ? ti('alerts.disabledBusy') : undefined}
                                        className="mt-2 gap-2 border-gray-600/50 text-gray-300 hover:text-gray-200"
                                    >
                                        <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                                        {cardT('common.actions.retry')}
                                    </Button>
                                </div>
                            ) : null}
                            {createQuoteMissing ? (
                                <p id="alerts-create-quote-required" role="status" className="text-sm text-gray-300">
                                    {ti('alerts.form.priceQuoteRequired')}
                                </p>
                            ) : null}
                            <Button onClick={handleCreateAlert} disabled={creating || createQuoteMissing} aria-busy={creating}
                                aria-describedby={createQuoteMissing ? 'alerts-create-quote-required' : createAllOff || channelsUnknown ? 'alerts-create-channel-summary' : undefined}
                                title={creating ? ti('alerts.disabledBusy') : createQuoteMissing ? ti('alerts.form.priceQuoteRequired') : undefined}
                                className="w-full min-h-[44px] text-sm">
                                {ti('alerts.create')}
                            </Button>
                        </div>
                    </DialogContent>
                </Dialog>

                <Dialog open={!showingCache && editing !== null} onOpenChange={(next) => {
                        if (!next) {
                            setEditing(null);
                            setEditData(null);
                            setEditError(null);
                        }
                    }}>
                    <DialogContent
                        className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-md"
                        onEscapeKeyDown={() => { setEditing(null); setEditData(null); setEditError(null); }}
                    >
                        <DialogHeader>
                            <DialogTitle className="text-gray-100">{ti('alerts.edit.title')}</DialogTitle>
                            <DialogDescription className="text-gray-400">
                                {editing ? getAlertLabel(editing) : ''}
                            </DialogDescription>
                        </DialogHeader>
                        {editData ? (
                            <div className="space-y-4 mt-4">
                                <AlertFormFields
                                    ids={{ symbol: 'edit-symbol', type: 'edit-type', operator: 'edit-operator', value: 'edit-value', severity: 'edit-severity' }}
                                    value={editData}
                                    onChange={setEditData}
                                />
                                <AlertChannelSummary
                                    id="alerts-edit-channel-summary"
                                    summary={editSummary}
                                    loadError={channelsLoadError}
                                    alertType={editData.type}
                                    warnNoChannel={false}
                                    onGoToChannels={goToChannels}
                                    onRetryChannels={retryChannels}
                                />
                                {editError ? (
                                    <div
                                        ref={editErrorRef}
                                        role="alert"
                                        tabIndex={-1}
                                        className="rounded-md border border-gray-600/40 bg-gray-500/10 p-3 text-sm text-gray-300 outline-none"
                                    >
                                        {editError}
                                    </div>
                                ) : null}
                                <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                                    <Button
                                        type="button"
                                        variant="outline"
                                        onClick={() => { setEditing(null); setEditData(null); setEditError(null); }}
                                        className="min-h-[44px] sm:min-h-0"
                                    >
                                        {cardT('common.actions.cancel')}
                                    </Button>
                                    <Button
                                        type="button"
                                        onClick={handleUpdateAlert}
                                        disabled={saving}
                                        aria-busy={saving}
                                        aria-describedby={channelsUnknown ? 'alerts-edit-channel-summary' : undefined}
                                        title={saving ? ti('alerts.disabledBusy') : undefined}
                                        className="min-h-[44px] sm:min-h-0"
                                    >
                                        {cardT('common.actions.save')}
                                    </Button>
                                </div>
                            </div>
                        ) : null}
                    </DialogContent>
                </Dialog>

                <Dialog open={!showingCache && snoozeTarget !== null} onOpenChange={(next) => {
                        if (!next) setSnoozeTarget(null);
                    }}>
                    <DialogContent className="surface-card bg-surface-1 border-gray-700 w-[calc(100vw-2rem)] sm:max-w-md">
                        <DialogHeader>
                            <DialogTitle className="text-gray-100">{ti('alerts.snooze.title')}</DialogTitle>
                            <DialogDescription className="text-gray-400">
                                {snoozeTarget ? getAlertLabel(snoozeTarget) : ''}
                            </DialogDescription>
                        </DialogHeader>
                        <div className="space-y-4 mt-4">
                            <div>
                                <Label htmlFor="snooze-until" className="text-gray-300">{ti('alerts.snooze.until')}</Label>
                                <Input
                                    id="snooze-until"
                                    type="date"
                                    min={localDateAfter(0)}
                                    value={snoozeDate}
                                    onChange={(event) => setSnoozeDate(event.target.value)}
                                    className="bg-surface-2 border-gray-600 text-gray-100 tabular-nums h-11 text-base sm:h-9 sm:text-sm"
                                />
                                <p className="mt-1 text-sm text-gray-400">{ti('alerts.snooze.note')}</p>
                            </div>
                            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                                <Button
                                    type="button"
                                    variant="outline"
                                    onClick={() => setSnoozeTarget(null)}
                                    className="min-h-[44px] sm:min-h-0"
                                >
                                    {cardT('common.actions.cancel')}
                                </Button>
                                <Button
                                    type="button"
                                    onClick={() => void handleSnooze()}
                                    disabled={snoozing !== null}
                                    aria-busy={snoozing !== null}
                                    title={snoozing !== null ? ti('alerts.disabledBusy') : undefined}
                                    className="min-h-[44px] sm:min-h-0"
                                >
                                    {ti('alerts.snooze.confirm')}
                                </Button>
                            </div>
                        </div>
                    </DialogContent>
                </Dialog>
            </div>

            {/* Un solo «Reintentar todo» arriba (vivo A12: cuatro botones
                «Reintentar» distintos en una pagina de dos tarjetas).
                loadAlerts() relee en paralelo las reglas, el estado de
                Telegram y la bandeja. Este botón reintenta todo el gestor.
                El reintento del banner de datos obsoletos (refrescar la
                copia guardada), el del dialogo de alta fallida y el del
                panel de Telegram son otros contextos y se quedan. */}
            {!loading && loadError && !cachedAt ? (
                <div className="mb-4">
                    <Button
                        type="button"
                        variant="outline"
                        onClick={() => void loadAlerts()}
                        className="min-h-[44px] gap-2"
                    >
                        <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                        {ti('alerts.retryAll')}
                    </Button>
                </div>
            ) : null}

            {!loading && cachedAt ? (
                <div className="mb-4">
                    <StaleDataBanner
                        cachedAtText={ti('ui.system.staleData', { time: f.formatUserDateTime(cachedAt) })}
                        retryLabel={cardT('common.actions.retry')}
                        onRetry={() => void loadAlerts()}
                    />
                    <p className="mt-2 text-sm text-gray-400">{ti('ui.system.staleReadOnly')}</p>
                </div>
            ) : null}


            {/* Disparadas ANTES de la lista de reglas: en vivo la
                cabecera dice «8 disparadas» pero la sección vivía al
                final, tras 793 reglas en 58 páginas; quien entra a ver
                qué ha saltado no debería bajar toda la lista. Ronda A12. */}
            {!loading && pageBusy && !page && !inboxError ? (
                <p role="status" className="mb-2 text-sm text-gray-400">
                    {ti(distinctTriggered.length ? 'alerts.triggered.previewBusy' : 'alerts.triggered.loadingReview')}
                </p>
            ) : null}
            {!loading && inboxError ? (
                <div role="status" className="mb-2 flex flex-wrap items-center gap-2 text-sm text-gray-400">
                    {ti('alerts.triggered.inboxError')}
                    <Button type="button" variant="outline" disabled={pageBusy} className="min-h-11"
                        onClick={() => {
                            const request = failedPage.current;
                            if (request) void loadPage(request.offset, request.priorityOnly, false, false, request.query);
                            else void loadAlerts(true);
                        }}>
                        {ti('common.actions.retry')}
                    </Button>
                </div>
            ) : null}
            {showInbox && !showingCache ? (
                <AlertBacklogPanel openCount={page?.openCount ?? null} onChanged={() => void loadAlerts(true)} />
            ) : null}
            {showInbox ? (
                <div className="mb-4 sm:mb-6" id="disparadas" aria-busy={pageBusy || inboxRefreshing}>
                    {channelsNotice ? <div className="mb-3">{channelsNotice}</div> : null}
                    <h3 className="flex flex-wrap items-center gap-1 text-base font-semibold text-gray-100">
                        {ti('alerts.triggered.title')}
                        <InfoTip label={ti('alerts.triggered.title')}>
                            {ti('alerts.triggered.severityInfo')}
                        </InfoTip>
                        {!pageBusy && triggeredView.actionableCount > 0 ? (
                            <span className="inline-flex items-center rounded-full border border-red-800 bg-red-950/40 px-2.5 py-0.5 text-sm font-medium text-red-200">
                                {ti('alerts.triggered.listPending', { count: triggeredView.actionableCount })}
                            </span>
                        ) : null}
                    </h3>
                    {page && (inboxRefreshing || pageBusy) && !inboxError ? (
                        <p role="status" aria-busy="true" className="mt-1 text-sm text-gray-400">
                            {ti('alerts.triggered.updating')}
                        </p>
                    ) : null}
                    {page ? (
                        <AlertInboxPager page={page} busy={pageBusy || triaging.size > 0} stale={inboxError || !!loadError} updating={alertsStaleUpdating(stalePollAttempt)}
                            onChange={(offset, priorityOnly) => void loadPage(offset, priorityOnly)} />
                    ) : pageBusy ? null : (() => {
                        const openItems = distinctTriggered.filter((item) => item.status === 'open');
                        if (openItems.length === 0) return null;
                        // Array.map passes the index as its second argument; displaySeverity expects a clock.
                        const nowMs = Date.now();
                        const severities = openItems.map((item) => displaySeverity(item, nowMs));
                        const counts = (['critical', 'high', 'medium', 'low', 'info'] as const)
                            .map((severity) => [severity, severities.filter((level) => level === severity).length] as const)
                            .filter(([, n]) => n > 0);
                        const keys = {
                            critical: 'alerts.triggered.groupSeverityCritical',
                            high: 'alerts.triggered.groupSeverityHigh',
                            medium: 'alerts.triggered.groupSeverityMedium',
                            low: 'alerts.triggered.groupSeverityLow',
                            info: 'alerts.triggered.groupSeverityInfo',
                        } as const;
                        return (
                            <p className="mt-1 text-sm text-gray-400" data-testid="triggered-severity-summary">
                                {ti('alerts.triggered.openSummary', {
                                    count: openItems.length,
                                    summary: counts.map(([severity, n]) => `${ti(keys[severity])} ×${n}`).join(' · '),
                                })}
                            </p>
                        );
                    })()}
                    {/* La búsqueda por ticker filtra toda la bandeja en
                        servidor antes de paginar; mientras esa página
                        llega se declara la búsqueda en curso y el
                        filtro local es solo un adelanto. */}
                    {searchingTicker ? (
                        <div role="status" aria-busy={serverSearchPending} className="mt-2 flex flex-wrap items-center gap-2 text-sm text-gray-300">
                            <span>
                                {serverSearchPending
                                    ? ti('alerts.triggered.searchingNote', { query: tickerQuery.trim() })
                                    : (page?.filteredTotal ?? 0) > 0
                                        ? ti('alerts.triggered.searchFilterNote', {
                                            query: tickerQuery.trim(),
                                            total: page?.filteredTotal ?? 0,
                                        })
                                        : ti('alerts.triggered.searchNoMatch', { query: tickerQuery.trim() })}
                            </span>
                            <Button type="button" variant="outline" size="sm" className="min-h-11 px-3"
                                onClick={clearTickerQuery}>
                                {ti('alerts.triggered.searchClear')}
                            </Button>
                        </div>
                    ) : null}
                    {triageBlocked && !showingCache && triggeredView.visible.length > 0 ? (
                        <p id="alerts-triage-blocked-reason" role="status" className="mt-2 text-sm text-gray-400">
                            {ti('alerts.triggered.triageBlockedReason')}
                        </p>
                    ) : null}
                    <div className="mt-2 space-y-3 sm:space-y-4">
                        {displayedGroups.map(({ group, items: groupItems }, groupIndex) => (
                          <Fragment key={group.key}>
                          {showScopeDividers && (groupIndex === 0
                            || displayedScopes[groupIndex] !== displayedScopes[groupIndex - 1]) ? (
                            <h4 className="pt-1 text-sm font-semibold uppercase tracking-wide text-gray-400">
                              {ti(displayedScopes[groupIndex] === 0
                                ? 'alerts.triggered.scopePortfolio'
                                : 'alerts.triggered.scopeOutside')}
                            </h4>
                          ) : null}
                          <section aria-label={group.ticker ?? ti('alerts.triggered.groupGeneral')}>
                            {/* Cabecera de grupo mínima: valor y familia. El
                                desglose por severidad ya va una vez en el
                                resumen de la bandeja y cada tarjeta lleva su
                                chip; repetirlo por grupo era ruido. El conteo
                                solo aparece si agrupa más de una, para que los
                                grupos sumen las filas de la página. */}
                            <h4 className="flex flex-wrap items-center gap-2 text-sm font-semibold text-gray-200">
                              {group.ticker ?? ti('alerts.triggered.groupGeneral')}
                              {group.ticker ? <span className="font-normal text-gray-400"> · {ti(group.alertType === 'news' ? 'alerts.triggered.groupFamily.news' : group.alertType === 'insider' ? 'alerts.triggered.groupFamily.insider' : group.alertType === 'filing' ? 'alerts.triggered.groupFamily.filing' : group.alertType === 'price' ? 'alerts.triggered.groupFamily.price' : 'alerts.triggered.groupFamily.other')}</span> : null}
                              {group.portfolioWeightPct > 0 ? <span className="font-normal tabular-nums text-teal-300">· {ti('alerts.triggered.groupWeight', { weight: f.formatNumber(group.portfolioWeightPct, { maximumFractionDigits: 1 }) })}</span> : null}
                              {group.items.length > 1 ? <span className="font-normal tabular-nums text-gray-400">· {ti('alerts.triggered.groupCount', { count: group.items.length })}</span> : null}
                            </h4>
                            <div className="mt-2 space-y-2">
                        {groupItems.map((item) => {
                            const severity = displaySeverity(item);
                            return (
                            <div
                                key={item.id}
                                className="surface-card rounded-lg border border-gray-700/50 bg-surface-2 px-3 py-2.5 sm:p-3"
                            >
                                <div className="flex flex-wrap items-baseline justify-between gap-2">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <p className="text-base font-semibold text-gray-100">{alertCardCopy(item, cardT, cardLocale).heading}</p>
                                        {severity === 'critical' || severity === 'high' ? (
                                            <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-sm ${severity === 'critical' ? 'border-red-800 text-red-200' : 'border-teal-800 text-teal-200'}`}>
                                                {ti(severity === 'critical' ? 'alerts.triggered.groupSeverityCritical' : 'alerts.triggered.groupSeverityHigh')}
                                            </span>
                                        ) : null}
                                        {item.status === 'acknowledged' ? (
                                            <span className="inline-flex items-center rounded-full border border-teal-800 px-2.5 py-0.5 text-sm text-teal-200">
                                                {ti('alerts.triggered.statusAcknowledged')}
                                            </span>
                                        ) : item.status === 'resolved' ? (
                                            <span className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-sm text-gray-300">
                                                {ti('alerts.triggered.statusResolved')}
                                            </span>
                                        ) : item.status === 'snoozed' ? (
                                            <span className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-sm text-gray-300">
                                                {ti('alerts.triggered.statusSnoozed')}
                                            </span>
                                        ) : null}
                                    </div>
                                    <time
                                        className="text-sm text-gray-400 tabular-nums"
                                        dateTime={item.triggeredAt ?? item.createdAt}
                                        suppressHydrationWarning
                                    >
                                        {item.triggeredAt
                                            ? ti('alerts.triggered.lastShot', { date: f.formatUserDateTime(item.triggeredAt) })
                                            : ti('alerts.triggered.created', { date: f.formatUserDateTime(item.createdAt) })}
                                    </time>
                                </div>
                                <TriggeredAlertEvidence item={item} t={cardT} locale={cardLocale} />
                                {/* Canal por tarjeta, solo si falló: el estado
                                    general va una vez arriba (channelsNotice) y
                                    en el panel; repetir «En la app» o
                                    «Telegram: sin registro» en cada fila era
                                    una fila de ruido por alerta. Un fallo sí
                                    es accionable y trae su motivo visible, no
                                    solo en el tooltip. */}
                                {[...new Set(item.channels)]
                                    .filter((channel) => item.deliveries[channel]?.status === 'failed')
                                    .map((channel) => {
                                        const delivery = item.deliveries[channel];
                                        const channelText = etiquetaCanal(channel, ti);
                                        const statusText = etiquetaEstadoEntrega('failed', ti);
                                        const reason = etiquetaErrorEntrega(delivery?.error, ti);
                                        return (
                                            <p
                                                key={channel}
                                                className="mr-1.5 mt-2 inline-flex flex-wrap items-center gap-1 rounded-full border border-red-800 px-2.5 py-0.5 text-sm text-red-300"
                                            >
                                                {channelText}: {statusText}{reason ? ` · ${reason}` : ''}
                                            </p>
                                        );
                                    })}
                                <div className="mt-2 flex items-stretch gap-2 sm:mt-3 sm:flex-wrap sm:items-center">
                                    {!showingCache && item.status !== 'acknowledged' && item.status !== 'resolved' ? (
                                        <Button
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            onClick={() => void handleTriage(item, 'acknowledge')}
                                            disabled={triageBlocked || triaging.has(item.id)}
                                            title={triaging.has(item.id) ? ti('alerts.triggered.busyReason') : triageBlocked ? ti('alerts.triggered.triageBlockedReason') : ti('alerts.triggered.acknowledgeHint')}
                                            aria-describedby={triageBlocked ? 'alerts-triage-blocked-reason' : undefined}
                                            aria-busy={triaging.has(item.id)}
                                            className="min-h-[44px] flex-1 gap-1.5 px-2 text-sm sm:min-h-11 sm:flex-none sm:px-3"
                                        >
                                            <Check aria-hidden="true" className="hidden h-3.5 w-3.5 min-[420px]:inline" />
                                            {ti('alerts.triggered.acknowledge')}
                                        </Button>
                                    ) : null}
                                    {!showingCache && item.status !== 'resolved' ? (
                                        <Button
                                            type="button"
                                            size="sm"
                                            onClick={() => void handleTriage(item, 'resolve')}
                                            disabled={triageBlocked || triaging.has(item.id)}
                                            title={triaging.has(item.id) ? ti('alerts.triggered.busyReason') : triageBlocked ? ti('alerts.triggered.triageBlockedReason') : ti('alerts.triggered.dismissHint')}
                                            aria-describedby={triageBlocked ? 'alerts-triage-blocked-reason' : undefined}
                                            aria-busy={triaging.has(item.id)}
                                            className="min-h-[44px] flex-1 gap-1.5 px-2 text-sm sm:min-h-11 sm:flex-none sm:px-3"
                                        >
                                            <EyeOff aria-hidden="true" className="hidden h-3.5 w-3.5 min-[420px]:inline" />
                                            {ti('alerts.triggered.dismiss')}
                                        </Button>
                                    ) : null}
                                    <Button
                                        type="button"
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => void handleViewAnalysis(item)}
                                        className="min-h-[44px] flex-1 gap-1.5 px-2 text-sm sm:min-h-11 sm:flex-none sm:px-3"
                                    >
                                        <FileSearch aria-hidden="true" className="hidden h-3.5 w-3.5 min-[420px]:inline" />
                                        {ti('alerts.triggered.viewAnalysis')}
                                    </Button>
                                </div>
                            </div>
                            );
                        })}
                            </div>
                          </section>
                          </Fragment>
                        ))}
                    </div>
                    {page?.priorityOnly && !searchingTicker && (hiddenPageItemCount > 0 || showAllPageItems) ? (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            aria-expanded={showAllPageItems}
                            onClick={() => setShowAllPageItemsPersisted((value) => !value)}
                            className="mt-3 min-h-[44px] px-3 text-sm sm:min-h-11"
                        >
                            {showAllPageItems
                                ? ti('alerts.triggered.showFewerPage')
                                : ti(hiddenPageItemCount === 1 ? 'alerts.triggered.showMorePageOne' : 'alerts.triggered.showMorePage', { count: hiddenPageItemCount })}
                        </Button>
                    ) : null}
                    {!page && !searchingTicker && (triggeredView.hiddenCount > 0 || showAllTriggered) ? (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            aria-expanded={showAllTriggered}
                            onClick={() => setShowAllTriggered((value) => !value)}
                            className="mt-3 min-h-[44px] px-3 text-sm sm:min-h-11"
                        >
                            {showAllTriggered
                                ? ti('alerts.triggered.showActionableOnly')
                                : ti('alerts.triggered.showRest', { count: triggeredView.hiddenCount })}
                        </Button>
                    ) : null}
                </div>
            ) : null}
            {loading ? (
                <div className="space-y-3 py-4" role="status" aria-busy="true">
                    {/* Mismo esqueleto de filas que el loading.tsx de ruta:
                        antes la ruta mostraba esqueleto y al montar el
                        gestor caía a un spinner suelto sobre vacío, dos
                        cargas distintas para la misma espera. Un único
                        texto accesible; las filas son decorativas. */}
                    <span className="sr-only">{cardT('common.states.loadingAlerts')}</span>
                    <div aria-hidden="true" className="space-y-3">
                        {Array.from({ length: 4 }).map((_, index) => (
                            <Skeleton className="h-14 w-full" key={index} />
                        ))}
                    </div>
                </div>
            ) : loadError && !cachedAt ? (
                <SectionLoadError
                    message={loadError.message}
                    onRetry={() => void loadAlerts()}
                    retryLabel={cardT('common.actions.retry')}
                    extra={loadError.cause === 'session' ? (
                        <Link href="/sign-in" className="mt-3 inline-flex min-h-[44px] items-center text-sm text-teal-300 hover:underline">
                            {ti('alerts.session.signIn')}
                        </Link>
                    ) : undefined}
                />
            ) : alerts.length === 0 ? (
                <div className="text-center py-8 text-gray-500">
                    <Bell aria-hidden="true" className="h-12 w-12 mx-auto mb-3 text-gray-500" />
                    <p>{cardT('common.states.noAlerts')}</p>
                    <p className="text-sm mt-2">{cardT('common.states.noAlertsHint')}</p>
                    {!showingCache && <Button
                        size="sm"
                        variant="outline"
                        className="mt-4 min-h-[44px] px-4 sm:min-h-0"
                        onClick={openCreateDialog}
                    >
                        <Plus aria-hidden="true" className="h-4 w-4" />
                        {ti('alerts.empty.createFirst')}
                    </Button>}
                </div>
            ) : (
                <div className="space-y-3 scroll-mt-24" id="reglas">
                    <AlertsList
                        alerts={alerts}
                        getLabel={getAlertLabel}
                        typeLabels={alertTypeLabels}
                        isSnoozed={(alert) => activeSnooze(alert.snoozedUntil) !== null}
                        renderDetail={renderAlertDetail}
                        actions={showingCache ? null : {
                            onEdit: openEdit,
                            onSnooze: (alert) => {
                                setSnoozeDate(localDateAfter(7));
                                setSnoozeTarget(alert);
                            },
                            onReactivate: handleReactivate,
                            onDelete: (alert) => setConfirmAlert(alert),
                            onBulkSnooze: (targets) => void handleBulkSnooze(targets),
                            onBulkDelete: (targets) => setConfirmBulk(targets),
                        }}
                        busy={{ snoozing, deleting, bulk: bulkWorking, bulkProgress }}
                        channelsNotice={showInbox ? null : channelsNotice}
                        query={tickerQuery}
                        onQueryChange={setTickerQuery}
                    />
                </div>
            )}

            <Dialog open={analysisTarget !== null} onOpenChange={(next) => {
                if (!next) {
                    setAnalysisTarget(null);
                    setAnalysisData(null);
                    setAnalysisError(null);
                }
            }}>
                <DialogContent className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="text-gray-100">{ti('alerts.triggered.analysisTitle')}</DialogTitle>
                        <DialogDescription className="text-gray-400">
                            {analysisTarget ? alertCardCopy(analysisTarget, cardT, cardLocale).heading : ''}
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 mt-2">
                        {analysisLoading ? (
                            <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisLoading')}</p>
                        ) : analysisError ? (
                            <p role="alert" className="text-sm text-gray-400">{analysisError}</p>
                        ) : !analysisData || analysisData.versions.length === 0 ? (
                            <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisEmpty')}</p>
                        ) : (
                            <div className="space-y-4">
                                {analysisData.versions.map((version) => (
                                    <div key={version.id} className="space-y-3 rounded-lg border border-gray-700/60 bg-surface-2 p-3">
                                        {version.sections.map((section, idx) => (
                                            <div key={`${version.id}-${section.key}-${idx}`} className="space-y-1">
                                                <p className="text-sm font-semibold text-gray-300">
                                                    {section.key}
                                                </p>
                                                <p className="text-sm text-gray-200 whitespace-pre-wrap">{section.body}</p>
                                            </div>
                                        ))}
                                        {version.citations.length > 0 ? (
                                            <div className="space-y-1.5 border-t border-gray-700/60 pt-2">
                                                <p className="text-sm font-semibold text-gray-300">
                                                    {ti('alerts.triggered.analysisCitations')}
                                                </p>
                                                {version.citations.map((citation) => (
                                                    <div key={citation.id} className="text-sm text-gray-200 space-y-0.5">
                                                        <p className="font-medium text-teal-300">
                                                            {citation.source} · {citation.as_of}
                                                        </p>
                                                        <p className="text-gray-400">{citation.excerpt}</p>
                                                        {/^https?:\/\//i.test(citation.url) ? (
                                                            <a
                                                                href={citation.url}
                                                                rel="noopener noreferrer"
                                                                target="_blank"
                                                                className="inline-flex min-h-[44px] items-center text-teal-400 hover:underline sm:min-h-0"
                                                            >
                                                                {ti('alerts.triggered.openDocument')}
                                                            </a>
                                                        ) : null}
                                                    </div>
                                                ))}
                                            </div>
                                        ) : null}
                                        {version.missing_data.length > 0 ? (
                                            <div className="space-y-1 border-t border-gray-700/60 pt-2">
                                                <p className="text-sm font-semibold text-gray-300">
                                                    {ti('alerts.triggered.analysisMissingData')}
                                                </p>
                                                <ul className="list-disc pl-4 text-sm text-gray-300 space-y-0.5">
                                                    {version.missing_data.map((entry, idx) => (
                                                        <li key={idx}>{entry}</li>
                                                    ))}
                                                </ul>
                                            </div>
                                        ) : null}
                                    </div>
                                ))}
                            </div>
                        )}
                    </div>
                </DialogContent>
            </Dialog>
            <ConfirmDialog
                open={!showingCache && confirmAlert !== null}
                onOpenChange={(next) => { if (!next) setConfirmAlert(null); }}
                title={ti('alerts.confirm.title')}
                description={confirmAlert ? ti('alerts.confirm.description', { label: getAlertLabel(confirmAlert) }) : ''}
                onConfirm={() => { if (confirmAlert) handleDeleteAlert(confirmAlert._id); }}
            />
            <ConfirmDialog
                open={!showingCache && confirmBulk !== null}
                onOpenChange={(next) => { if (!next) setConfirmBulk(null); }}
                title={ti('alerts.confirm.bulkDeleteTitle')}
                description={confirmBulk ? ti(confirmBulk.length === 1 ? 'alerts.confirm.bulkDeleteDescriptionOne' : 'alerts.confirm.bulkDeleteDescription', { count: confirmBulk.length }) : ''}
                confirmLabel={ti('common.actions.delete')}
                onConfirm={() => { if (confirmBulk) { const targets = confirmBulk; setConfirmBulk(null); void handleBulkDelete(targets); } }}
            />
        </Card>
        {!showingCache ? deliveryChannels : null}
        </>
    );
}

/**
 * `useSearchParams` exige Suspense en el árbol del cliente; el contenido real
 * vive en AlertsManager y aquí se envuelve para cumplir el contrato de Next.
 */
export default function AlertsManagerWithSuspense({ userId, deliveryChannels, defaultAlertType }: { userId?: string | null; deliveryChannels?: ReactNode; defaultAlertType?: AlertType }) {
    const t = useT();
    return (
        <Suspense fallback={<div className="py-8 text-center text-gray-500">{t('common.states.loadingAlerts')}</div>}>
            <AlertsManager key={userId ?? 'anonymous'} userId={userId} deliveryChannels={deliveryChannels} defaultAlertType={defaultAlertType} />
        </Suspense>
    );
}
