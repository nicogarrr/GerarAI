'use client';

import { useEffect, useState } from 'react';

import Link from 'next/link';

import { useLocale, useT } from '@/lib/i18n/client';
import type { BackendStatusHistorySnapshot } from '@/lib/system/backend-status-history';
import { isStatusImpact, type StatusImpact } from '@/lib/system/status-impact';
import {
    classifyProbeResponse,
    parseProbeSince,
    PROBE_CLIENT_TIMEOUT_MS,
    PROBE_CONFIRM_RETRY_MS,
    PROBE_POLL_MS,
    PROBE_UNKNOWN_CONFIRMATIONS,
} from '@/lib/system/status-probe-reading';
import type {
    BackendStatus,
    ComponentFreshness,
    ComponentStatus,
    ProviderIssue,
    ServiceComponent,
    ServiceComponents,
} from '@/lib/system/backend-status-probe';

type Status = 'loading' | BackendStatus | 'unknown';

/** Cuerpo de /api/backend-status tal como se lee en cliente (sin validar). */
type ProbeResponseBody = {
    status?: unknown;
    components?: unknown;
    freshness?: unknown;
    providerIssues?: unknown;
    impact?: unknown;
    since?: unknown;
};

const COMPONENT_ORDER: readonly ServiceComponent[] = [
    'web',
    'auth',
    'engine',
    'database',
    'schema',
    'scheduler',
    'redis',
    'search',
    'storage',
    'pool',
    'queues',
    'news',
    'notifications',
    'providers',
    'embeddings',
    'llm',
];

// Claves literales (no plantilla) para que el chequeo i18n y el tipo de
// t() vean cada uso.
function componentLabel(
    t: ReturnType<typeof useT>,
    component: ServiceComponent,
): string {
    return {
        web: t('help.status.components.web'),
        auth: t('help.status.components.auth'),
        engine: t('help.status.components.engine'),
        database: t('help.status.components.database'),
        schema: t('help.status.components.schema'),
        scheduler: t('help.status.components.scheduler'),
        redis: t('help.status.components.redis'),
        search: t('help.status.components.search'),
        storage: t('help.status.components.storage'),
        pool: t('help.status.components.pool'),
        queues: t('help.status.components.queues'),
        news: t('help.status.components.news'),
        notifications: t('help.status.components.notifications'),
        providers: t('help.status.components.providers'),
        embeddings: t('help.status.components.embeddings'),
        llm: t('help.status.components.llm'),
    }[component];
}

/** Pantallas que dependen de cada componente: un componente degradado
 *  sin decir qué pantalla toca no le sirve a nadie para saber si lo
 *  suyo funciona. Claves literales, como componentLabel. */
function componentAffected(
    t: ReturnType<typeof useT>,
    component: ServiceComponent,
): string {
    return {
        web: t('help.status.affected.web'),
        auth: t('help.status.affected.auth'),
        engine: t('help.status.affected.engine'),
        database: t('help.status.affected.database'),
        schema: t('help.status.affected.schema'),
        scheduler: t('help.status.affected.scheduler'),
        redis: t('help.status.affected.redis'),
        search: t('help.status.affected.search'),
        storage: t('help.status.affected.storage'),
        pool: t('help.status.affected.pool'),
        queues: t('help.status.affected.queues'),
        news: t('help.status.affected.news'),
        notifications: t('help.status.affected.notifications'),
        providers: t('help.status.affected.providers'),
        embeddings: t('help.status.affected.embeddings'),
        llm: t('help.status.affected.llm'),
    }[component];
}

function componentStateLabel(
    t: ReturnType<typeof useT>,
    state: ComponentStatus,
): string {
    return {
        ok: t('help.status.stateOk'),
        degraded: t('help.status.stateDegraded'),
        down: t('help.status.stateDown'),
        unknown: t('help.status.stateUnknown'),
    }[state];
}

function dotClass(status: Status | ComponentStatus): string {
    return status === 'ok' ? 'bg-nav-active'
        : status === 'degraded' ? 'bg-orange-400 appearance-light:bg-orange-700'
        : status === 'down' ? 'bg-red-400 appearance-light:bg-destructive' : 'bg-gray-500 appearance-light:bg-ink-muted';
}

function parseComponents(value: unknown): ServiceComponents | null {
    if (typeof value !== 'object' || value === null) return null;
    const raw = value as Record<string, unknown>;
    const components = {} as ServiceComponents;
    for (const component of COMPONENT_ORDER) {
        const state = raw[component];
        components[component] =
            state === 'ok' || state === 'degraded' || state === 'down' ? state : 'unknown';
    }
    return components;
}


function parseProviderIssues(value: unknown): ProviderIssue[] {
    if (!Array.isArray(value)) return [];
    return value.filter((issue): issue is ProviderIssue =>
        typeof issue === 'object' && issue !== null
        && typeof (issue as ProviderIssue).key === 'string'
        && typeof (issue as ProviderIssue).name === 'string'
        && ['rate_limited', 'circuit_open', 'probing'].includes((issue as ProviderIssue).reason));
}

function parseFreshness(value: unknown): ComponentFreshness {
    if (typeof value !== 'object' || value === null) return {};
    const raw = value as Record<string, unknown>;
    const freshness: ComponentFreshness = {};
    for (const component of ['scheduler', 'news', 'notifications'] as const) {
        const entry = raw[component];
        if (typeof entry === 'object' && entry !== null) {
            const lastRunAt = (entry as Record<string, unknown>).lastRunAt;
            freshness[component] = {
                lastRunAt:
                    typeof lastRunAt === 'string' && !Number.isNaN(Date.parse(lastRunAt))
                        ? lastRunAt
                        : null,
            };
        }
    }
    return freshness;
}

/**
 * Estado público del servicio por componente: traduce la sonda a
 * lenguaje llano. Sin datos internos: solo operativo/degradado/caído/
 * no se pudo comprobar, componente a componente.
 *
 * `initialStatus`/`initialComponents` vienen resueltos del servidor
 * (/estado espera la sonda compartida), así el primer pintado ya dice
 * el estado real en vez de «Comprobando…». Al montar se refresca
 * contra /api/backend-status (cacheada 15 s en servidor). Solo un
 * cuerpo con contrato confirma un estado nuevo —caída incluida—: un
 * refresco ilegible (red, 502 del proxy sin contrato, timeout) no
 * borra el estado del SSR al primer intento, porque eso pintaba un
 * falso «Caído» segundos después del primer pintado bueno mientras la
 * banda global, con la misma sonda, decía otra cosa. Dos lecturas
 * seguidas sin confirmar (con reintento corto entre ellas) sí pasan a
 * «sin comprobar»: un «Operativo» que ya no se puede confirmar no se
 * conserva indefinidamente. Misma regla que la banda global.
 */
export default function ServiceStatus({
    initialStatus,
    initialComponents,
    initialFreshness,
    initialHistory,
    initialProviderIssues,
    initialSince,
    initialImpact,
}: {
    initialStatus?: BackendStatus;
    /** Impacto de la sonda del SSR: proveedor externo, servicio o caída. */
    initialImpact?: StatusImpact;
    initialComponents?: ServiceComponents;
    initialFreshness?: ComponentFreshness;
    initialHistory?: BackendStatusHistorySnapshot;
    initialProviderIssues?: ProviderIssue[];
    /** `since` de la sonda del SSR: la misma hora que pinta la banda. */
    initialSince?: string | null;
}) {
    const t = useT();
    const locale = useLocale();
    const intlLocale = locale === 'en' ? 'en-GB' : 'es-ES';
    // Hora de Madrid siempre, con su sigla (CET/CEST): sin timeZone el SSR
    // (servidor en UTC) pintaba una hora y el navegador otra según dónde
    // estuviera el visitante, y la «última comprobación» parecía de otra
    // hora. Fijada, servidor y cliente coinciden.
    const formatWhen = (iso: string) => new Intl.DateTimeFormat(intlLocale, {
        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
        timeZone: 'Europe/Madrid', timeZoneName: 'short',
    }).format(new Date(iso));
    const [status, setStatus] = useState<Status>(initialStatus ?? 'loading');
    const [components, setComponents] = useState<ServiceComponents | null>(
        initialComponents ?? null,
    );
    const [freshness, setFreshness] = useState<ComponentFreshness>(initialFreshness ?? {});
    const [providerIssues, setProviderIssues] = useState<ProviderIssue[]>(initialProviderIssues ?? []);
    const [impact, setImpact] = useState<StatusImpact>(initialImpact ?? 'service');
    const [since, setSince] = useState<string | null>(
        initialStatus === 'degraded' || initialStatus === 'down'
            ? parseProbeSince({ since: initialSince ?? null })
            : null,
    );

    useEffect(() => {
        let cancelled = false;
        let unknownStreak = 0;
        let confirmTimer: number | null = null;
        let inFlight: AbortController | null = null;
        const load = async (): Promise<void> => {
            // Sin solapes: el poll y el reintento de confirmación no
            // lanzan una segunda sonda con una ya en vuelo (la caché
            // servidor coalesce, pero el cliente no debe amplificar).
            if (inFlight) return;
            const controller = new AbortController();
            inFlight = controller;
            // Presupuesto cliente compartido con la banda y mayor que
            // el servidor: antes este fetch no tenía timeout y un
            // motor colgado dejaba el estado del SSR sin refrescar
            // para siempre, sin pasar siquiera a «sin comprobar».
            const timeout = window.setTimeout(() => controller.abort(), PROBE_CLIENT_TIMEOUT_MS);
            let body: ProbeResponseBody | null = null;
            try {
                const res = await fetch('/api/backend-status', { cache: 'no-store', signal: controller.signal });
                // Tipo explícito, no `typeof body`: con body estrechado a
                // null el cast dejaba el flujo en null y el cuerpo bueno
                // caía a never al leer components/freshness/providerIssues.
                body = (await res.json().catch(() => null)) as ProbeResponseBody | null;
            } catch {
                body = null;
            } finally {
                window.clearTimeout(timeout);
                if (inFlight === controller) inFlight = null;
            }
            if (cancelled) return;
            const confirmed = classifyProbeResponse(body);
            if (confirmed !== 'unknown' && body) {
                unknownStreak = 0;
                setStatus(confirmed);
                setComponents(parseComponents(body.components));
                setFreshness(parseFreshness(body.freshness));
                setProviderIssues(parseProviderIssues(body.providerIssues));
                // Sin impacto declarado (sonda anterior) no se afirma
                // proveedor: consta servicio hasta que la sonda lo separe.
                setImpact(isStatusImpact(body.impact) ? body.impact : 'service');
                // La hora sale del `since` de esta misma sonda, como en
                // la banda global: antes /estado usaba la transición
                // confirmada del historial (regla más lenta) y ambas
                // pantallas podían decir horas distintas del mismo aviso.
                setSince(confirmed === 'ok' ? null : parseProbeSince(body));
                return;
            }
            unknownStreak += 1;
            if (unknownStreak < PROBE_UNKNOWN_CONFIRMATIONS) {
                confirmTimer = window.setTimeout(() => { void load(); }, PROBE_CONFIRM_RETRY_MS);
                return;
            }
            setStatus('unknown');
            setComponents(null);
            setFreshness({});
            setProviderIssues([]);
            setImpact('service');
            setSince(null);
        };
        void load();
        // Misma cadencia que la banda global: antes /estado solo
        // cargaba al montar y, tras una recuperación, seguía diciendo
        // «Caído» indefinidamente mientras readiness y la banda ya
        // decían operativo (2026-12-18). Oculta no sondea.
        const poll = window.setInterval(() => {
            if (document.visibilityState === 'visible') void load();
        }, PROBE_POLL_MS);
        return () => {
            cancelled = true;
            window.clearInterval(poll);
            if (confirmTimer !== null) window.clearTimeout(confirmTimer);
            inFlight?.abort();
            inFlight = null;
        };
    }, []);

    // Titular honesto: si algún componente consta no-ok (inicio de sesión
    // o IA degradados, o sin comprobar porque la sonda es anterior), el
    // titular no dice «Operativo» aunque el agregado llegue en ok.
    const effectiveStatus: Status =
        status === 'ok' && components && COMPONENT_ORDER.some((component) => components[component] !== 'ok')
            ? 'degraded'
            : status;
    const label = {
        loading: t('help.status.loading'),
        ok: t('help.status.ok'),
        degraded: t('help.status.degraded'),
        down: t('help.status.down'),
        unknown: t('help.status.unknown'),
    }[effectiveStatus];

    // Presentación honesta y compacta (capturas 2026-12-15): con
    // proveedores e IA degradados y el resto operativo, la página decía
    // «Degradado: algún componente…», repetía 13 filas «Operativo» con
    // jerga (esquema, pool, caché) y especulaba «por ejemplo, cuota
    // agotada» sin que la sonda distinga la causa. Ahora el titular es
    // «Funcionando con limitaciones», se nombran los afectados con las
    // pantallas que tocan, el resto operativo va en una línea y la causa
    // no se afirma si la comprobación no la distingue.
    const severity: Record<ComponentStatus, number> = { down: 0, degraded: 1, unknown: 2, ok: 3 };
    const affected = components
        ? COMPONENT_ORDER.filter((component) => components[component] !== 'ok')
            .sort((a, b) => severity[components[a]] - severity[components[b]])
        : [];
    const operational = components
        ? COMPONENT_ORDER.filter((component) => components[component] === 'ok')
        : [];
    const listFormat = new Intl.ListFormat(intlLocale, { style: 'long', type: 'conjunction' });
    const affectedList = components
        ? listFormat.format(affected.map((component) =>
            `${componentLabel(t, component)} (${componentStateLabel(t, components[component]).toLowerCase()})`))
        : '';
    const operationalList = listFormat.format(
        operational.map((component) => componentLabel(t, component)),
    );
    // Con detalle de proveedor ya hay causa real nombrada abajo: el
    // «esta comprobación no distingue la causa» solo queda para la IA o
    // para proveedores degradados sin detalle (sonda anterior).
    // Con impacto de proveedor la causa ya consta (cuota/límites) y se
    // explica como tal; el «no distingue la causa» queda para el
    // degradado del servicio sin detalle de proveedor.
    const providerOnly = effectiveStatus === 'degraded' && impact === 'provider';
    const causeUnknown = components !== null && !providerOnly && (
        components.llm === 'degraded' || components.llm === 'down'
        || ((components.providers === 'degraded' || components.providers === 'down')
            && providerIssues.length === 0)
    );
    // Historial sin ruido: una línea de resumen y desde cuándo está el
    // estado actual confirmado. La lista de transiciones repetía
    // degradado/caído/degradado por parpadeos de la sonda; el recuento
    // solo suma comprobaciones confirmadas (la caída, al instante).
    const latestTransition = initialHistory?.transitions[0] ?? null;
    // Manda el `since` de la sonda (el de la banda global); la
    // transición del historial solo respalda cuando la sonda no trae
    // hora (p. ej. estado ok, que no lleva `since`).
    const currentSince = since && (effectiveStatus === 'degraded' || effectiveStatus === 'down')
        ? { status: effectiveStatus, at: since }
        : latestTransition?.status === effectiveStatus ? latestTransition : null;
    const windowChecks = initialHistory?.windowChecks ?? 0;

    return (
        <div>
            <p role="status" className="flex items-center gap-3 text-base font-medium text-ink-heading">
                <span aria-hidden="true" className={`inline-block h-3 w-3 shrink-0 rounded-full ${dotClass(effectiveStatus)}`} />
                {effectiveStatus === 'degraded' && !components ? t('help.status.degradedUnknown') : label}
            </p>
            {components && affected.length > 0 ? (
                <p className="mt-2 text-sm leading-6 text-chrome-ink">
                    {operational.length > 0
                        ? `${t('help.status.affectedSummary', { list: affectedList })} ${t('help.status.restOk', {
                            count: operational.length,
                            total: COMPONENT_ORDER.length,
                        })}`
                        : t('help.status.affectedSummary', { list: affectedList })}
                </p>
            ) : null}
            {providerOnly ? (
                <p className="mt-1 text-sm leading-6 text-ink-secondary">{t('help.status.providerImpact')}</p>
            ) : null}
            {causeUnknown ? (
                <p className="mt-1 text-sm leading-6 text-ink-secondary">{t('help.status.causeUnknown')}</p>
            ) : null}
            {initialHistory?.checkedAt ? (
                <p className="mt-2 text-sm text-ink-secondary">
                    {t('help.status.checkedAt', { when: formatWhen(initialHistory.checkedAt) })}
                </p>
            ) : null}
            {currentSince ? (
                <p className="mt-1 flex items-center gap-2 text-sm text-ink-secondary">
                    <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotClass(currentSince.status)}`} />
                    {t('help.status.sinceState', {
                        state: componentStateLabel(t, currentSince.status),
                        when: formatWhen(currentSince.at),
                    })}
                </p>
            ) : null}
            {affected.length > 0 && components ? (
                <>
                    <h2 className="mt-6 text-sm font-semibold tracking-wide text-chrome-ink uppercase">
                        {t('help.status.attentionTitle')}
                    </h2>
                    <ul className="mt-3 divide-y divide-theme-separator/50">
                        {affected.map((component) => {
                            const lastRunAt =
                                component === 'scheduler' || component === 'news' || component === 'notifications'
                                    ? freshness[component]?.lastRunAt
                                    : null;
                            return (
                                <li
                                    key={component}
                                    className="flex min-h-11 items-center justify-between gap-3 py-2 text-sm"
                                >
                                    <span className="text-ink-emphasis">
                                        {componentLabel(t, component)}
                                        <span className="block text-sm text-ink-secondary">
                                            {t(components[component] === 'unknown'
                                                ? 'help.status.affectedUnknown'
                                                : 'help.status.affectedLabel', { screens: componentAffected(t, component) })}
                                        </span>
                                        {lastRunAt ? (
                                            <span className="block text-sm text-ink-secondary">
                                                {t('help.status.lastRunAt', { when: formatWhen(lastRunAt) })}
                                            </span>
                                        ) : null}
                                        {component === 'providers' ? providerIssues.map((issue) => (
                                            <span className="block text-sm text-chrome-ink" key={issue.key}>
                                                {t(
                                                    issue.reason === 'rate_limited'
                                                        ? 'help.status.providerIssueRateLimited'
                                                        : issue.reason === 'circuit_open'
                                                            ? 'help.status.providerIssueCircuitOpen'
                                                            : 'help.status.providerIssueProbing',
                                                    { name: issue.name },
                                                )}
                                            </span>
                                        )) : null}
                                    </span>
                                    <span className="flex shrink-0 items-center gap-2 text-ink-secondary">
                                        <span
                                            aria-hidden="true"
                                            className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotClass(components[component])}`}
                                        />
                                        {componentStateLabel(t, components[component])}
                                    </span>
                                </li>
                            );
                        })}
                    </ul>
                </>
            ) : null}
            {components && operational.length > 0 ? (
                <p className="mt-4 flex items-start gap-2 text-sm leading-6 text-ink-secondary">
                    <span aria-hidden="true" className="mt-1.5 inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-nav-active" />
                    {t('help.status.operationalList', {
                        count: operational.length,
                        total: COMPONENT_ORDER.length,
                        list: operationalList,
                    })}
                </p>
            ) : null}
            {!components && status !== 'loading' ? (
                <p className="mt-4 text-sm leading-6 text-ink-secondary">
                    {t('help.status.uncheckedList', {
                        list: listFormat.format(COMPONENT_ORDER.map((component) => componentLabel(t, component))),
                    })}
                </p>
            ) : null}
            {initialHistory ? (
                <div className="mt-6 border-t border-theme-separator/50 pt-5">
                    <h2 className="text-base font-semibold text-ink-emphasis">{t('help.status.historyTitle')}</h2>
                    {/* Visible, no tras la (i): si el registro se reinicia
                        en cada despliegue o se guarda entre ellos cambia
                        cómo se lee el recuento de abajo, y con
                        la nota escondida la página parecía prometer un
                        historial de 30 días que quizá acababa de nacer. */}
                    <p className="mt-2 text-sm leading-6 text-ink-secondary">
                        {t(initialHistory.persistent ? 'help.status.uptimeNotePersistent' : 'help.status.uptimeNote', { days: initialHistory.windowDays })}
                    </p>
                    {initialHistory.checks > 0 ? (
                        <p className="mt-2 text-sm leading-6 text-ink-secondary">
                            {windowChecks > 0
                                // Recuento, no porcentaje: la cadencia de
                                // la sonda depende de visitas y un
                                // «68,7 % operativas» se leía como
                                // disponibilidad aunque buena parte del
                                // resto fuera cuota de terceros. El
                                // degradado va separado en proveedor
                                // externo y servicio.
                                ? t('help.status.historySummary', {
                                    days: initialHistory.windowDays,
                                    checks: windowChecks,
                                    okChecks: initialHistory.windowOkChecks,
                                    providerChecks: initialHistory.windowProviderChecks,
                                    serviceChecks: initialHistory.windowServiceDegradedChecks,
                                    downChecks: initialHistory.windowDownChecks,
                                })
                                : t('help.status.historyNoSplit', {
                                    days: initialHistory.windowDays,
                                    checks: initialHistory.checks,
                                })}
                        </p>
                    ) : null}
                    {initialHistory.windowUnclassifiedDegradedChecks > 0 ? (
                        <p className="mt-1 text-sm leading-6 text-ink-secondary">
                            {t('help.status.historyUnclassified', {
                                unclassifiedChecks: initialHistory.windowUnclassifiedDegradedChecks,
                            })}
                        </p>
                    ) : null}
                    {/* Contexto visible (QA 2026-12-16): el recuento solo
                        no decía qué cuenta una comprobación ni qué separa
                        proveedor de servicio; la explicación va visible,
                        no tras la (i). */}
                    {initialHistory.checks > 0 ? (
                        <>
                            <p className="mt-2 text-sm leading-6 text-ink-muted">
                                {t('help.status.historyWhat', { total: COMPONENT_ORDER.length })}
                            </p>
                            <p className="mt-1 text-sm leading-6 text-ink-muted">
                                {t('help.status.historyLimited')}
                            </p>
                        </>
                    ) : null}
                </div>
            ) : null}
            {/* La sección era solo un título con la (i): parecía vacía
                (QA 2026-12-16). La respuesta (no hay suscripción automática;
                se atiende desde Ayuda) va visible, no tras un toque. */}
            <div className="mt-6 border-t border-theme-separator/50 pt-5">
                <h2 className="text-base font-semibold text-ink-emphasis">
                    {t('help.status.subscribeTitle')}
                </h2>
                <p className="mt-2 text-sm leading-6 text-ink-secondary">
                    {t('help.status.subscribeText')}{' '}
                    <Link href="/help" className="inline-flex min-h-11 items-center text-nav-active underline underline-offset-4 hover:text-accent-ink">
                        {t('help.status.subscribeLink')}
                    </Link>
                </p>
            </div>
        </div>
    );
}
