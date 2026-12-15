'use client';

import { useEffect, useState } from 'react';

import Link from 'next/link';

import { useLocale, useT } from '@/lib/i18n/client';
import type { BackendStatusHistorySnapshot } from '@/lib/system/backend-status-history';
import type {
    BackendStatus,
    ComponentFreshness,
    ComponentStatus,
    ServiceComponent,
    ServiceComponents,
} from '@/lib/system/backend-status-probe';

type Status = 'loading' | BackendStatus | 'unknown';

const COMPONENT_ORDER: readonly ServiceComponent[] = [
    'web',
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
    return status === 'ok' ? 'bg-teal-400'
        : status === 'degraded' ? 'bg-orange-400'
        : status === 'down' ? 'bg-red-400' : 'bg-gray-500';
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
 * contra /api/backend-status (cacheada 5 s en servidor). Si el refresco
 * falla —red, 502 del proxy, cuerpo ilegible— el estado pasa a caído/
 * desconocido: NUNCA se conserva un «Operativo» anterior que ya no se
 * ha podido confirmar (antes un refresco fallido dejaba el ok del SSR
 * en pantalla aunque el servicio hubiera caído después).
 */
export default function ServiceStatus({
    initialStatus,
    initialComponents,
    initialFreshness,
    initialHistory,
}: {
    initialStatus?: BackendStatus;
    initialComponents?: ServiceComponents;
    initialFreshness?: ComponentFreshness;
    initialHistory?: BackendStatusHistorySnapshot;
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

    useEffect(() => {
        let cancelled = false;
        fetch('/api/backend-status', { cache: 'no-store' })
            .then(async (res) => {
                const body = await res.json().catch(() => null) as {
                    status?: unknown;
                    components?: unknown;
                    freshness?: unknown;
                } | null;
                if (cancelled) return;
                if (body?.status === 'ok' || body?.status === 'degraded' || body?.status === 'down') {
                    setStatus(body.status);
                    setComponents(parseComponents(body.components));
                    setFreshness(parseFreshness(body.freshness));
                } else if (res.status >= 500) {
                    // La propia sonda responde 5xx sin contrato: el
                    // servicio no está operativo, digan lo que digan
                    // los datos anteriores.
                    setStatus('down');
                    setComponents(null);
                    setFreshness({});
                } else {
                    setStatus('unknown');
                    setComponents(null);
                    setFreshness({});
                }
            })
            .catch(() => {
                if (!cancelled) {
                    setStatus('unknown');
                    setComponents(null);
                    setFreshness({});
                }
            });
        return () => { cancelled = true; };
    }, []);

    const label = {
        loading: t('help.status.loading'),
        ok: t('help.status.ok'),
        degraded: t('help.status.degraded'),
        down: t('help.status.down'),
        unknown: t('help.status.unknown'),
    }[status];

    return (
        <div>
            <p role="status" className="flex items-center gap-3 text-base text-gray-200">
                <span aria-hidden="true" className={`inline-block h-3 w-3 shrink-0 rounded-full ${dotClass(status)}`} />
                {label}
            </p>
            {initialHistory?.checkedAt ? (
                <p className="mt-2 text-sm text-gray-400">
                    {t('help.status.checkedAt', { when: formatWhen(initialHistory.checkedAt) })}
                </p>
            ) : null}
            {/* IA sin comprobar no es IA caída, y «el resto sigue
                disponible» solo se dice si el resto está comprobado ok:
                con otro componente degradado era falso. */}
            {components && components.llm === 'unknown' ? (
                <p className="mt-2 text-sm leading-6 text-gray-300">{t('help.status.llmUnknownNote')}</p>
            ) : components && components.llm !== 'ok' ? (
                <p className="mt-2 text-sm leading-6 text-gray-300">
                    {t(COMPONENT_ORDER.every((component) => component === 'llm' || components[component] === 'ok')
                        ? 'help.status.llmNote'
                        : 'help.status.llmNotePartial')}
                </p>
            ) : null}
            {components && components.scheduler !== 'ok' ? (
                <p className="mt-2 text-sm leading-6 text-gray-300">{t('help.status.schedulerNote')}</p>
            ) : null}
            {/* Sin componentes confirmados (refresco fallido o aún
                comprobando) la lista NO desaparece dejando el panel oscuro
                vacío: cada fila dice «Sin comprobar», que es lo honesto. */}
            <h2 className="mt-6 text-sm font-semibold tracking-wide text-gray-300 uppercase">
                {t('help.status.componentsTitle')}
            </h2>
            <ul className="mt-3 divide-y divide-gray-700/50">
                {COMPONENT_ORDER.map((component) => {
                    const lastRunAt =
                        component === 'scheduler' || component === 'news' || component === 'notifications'
                            ? freshness[component]?.lastRunAt
                            : null;
                    return (
                    <li
                        key={component}
                        className="flex min-h-11 items-center justify-between gap-3 py-2 text-sm"
                    >
                        <span className="text-gray-200">
                            {componentLabel(t, component)}
                            {lastRunAt ? (
                                <span className="block text-xs text-gray-500">
                                    {t('help.status.lastRunAt', { when: formatWhen(lastRunAt) })}
                                </span>
                            ) : null}
                            {components && components[component] !== 'ok' ? (
                                <span className="block text-xs text-gray-500">
                                    {t(components[component] === 'unknown'
                                        ? 'help.status.affectedUnknown'
                                        : 'help.status.affectedLabel', { screens: componentAffected(t, component) })}
                                </span>
                            ) : null}
                        </span>
                        <span className="flex items-center gap-2 text-gray-400">
                            <span
                                aria-hidden="true"
                                className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotClass(components?.[component] ?? 'unknown')}`}
                            />
                            {componentStateLabel(t, components?.[component] ?? 'unknown')}
                        </span>
                    </li>
                    );
                })}
            </ul>
            {initialHistory ? (
                <div className="mt-6 border-t border-gray-700/50 pt-5">
                    <h2 className="text-base font-semibold text-gray-200">{t('help.status.historyTitle')}</h2>
                    {initialHistory.checks > 0 ? (
                        <p className="mt-2 text-sm leading-6 text-gray-400">
                            {/* Sin alarmismo: un degradado conocido (cuota IA)
                                contaba como no operativo y el historial decía
                                «0 % operativo» con el servicio en pie. El
                                titular es «sin caída»; degradado va aparte. */}
                            {(initialHistory.splitChecks ?? 0) >= 20 ? (
                                <>
                                    {t('help.status.noDowntime', {
                                        percent: new Intl.NumberFormat(intlLocale, { style: 'percent', maximumFractionDigits: 1 }).format(1 - (initialHistory.downChecks ?? 0) / (initialHistory.splitChecks ?? 1)),
                                        checks: initialHistory.splitChecks ?? 0,
                                        since: initialHistory.since ? formatWhen(initialHistory.since) : '',
                                    })}
                                    {(initialHistory.degradedChecks ?? 0) > 0 ? (
                                        <> {t('help.status.degradedShare', {
                                            percent: new Intl.NumberFormat(intlLocale, { style: 'percent', maximumFractionDigits: 1 }).format((initialHistory.degradedChecks ?? 0) / (initialHistory.splitChecks ?? 1)),
                                        })}</>
                                    ) : null}
                                </>
                            ) : t('help.status.historyNoSplit', {
                                checks: initialHistory.checks,
                                since: initialHistory.since ? formatWhen(initialHistory.since) : '',
                            })}
                        </p>
                    ) : null}
                    <p className="mt-1 text-sm leading-6 text-gray-500">{t(initialHistory.persistent ? 'help.status.uptimeNotePersistent' : 'help.status.uptimeNote')}</p>
                    {initialHistory.transitions.length > 0 ? (
                        <ul className="mt-3 space-y-1 text-sm text-gray-400">
                            {initialHistory.transitions.slice(0, 3).map((transition) => (
                                <li key={`${transition.at}-${transition.status}`} className="flex min-h-11 flex-wrap items-center gap-x-3">
                                    <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotClass(transition.status)}`} />
                                    <span className="text-gray-200">{componentStateLabel(t, transition.status)}</span>
                                    <span>{t('help.status.transitionSince', { when: formatWhen(transition.at) })}</span>
                                </li>
                            ))}
                        </ul>
                    ) : null}
                </div>
            ) : null}
            <div className="mt-6 border-t border-gray-700/50 pt-5">
                <h2 className="text-base font-semibold text-gray-200">{t('help.status.subscribeTitle')}</h2>
                <p className="mt-2 text-sm leading-6 text-gray-400">
                    {t('help.status.subscribeText')}{' '}
                    <Link href="/help" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
                        {t('help.status.subscribeLink')}
                    </Link>
                </p>
            </div>
        </div>
    );
}
