'use client';

import { useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import type {
    BackendStatus,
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
        embeddings: t('help.status.components.embeddings'),
        llm: t('help.status.components.llm'),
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
        : status === 'degraded' ? 'bg-amber-400'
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
}: {
    initialStatus?: BackendStatus;
    initialComponents?: ServiceComponents;
}) {
    const t = useT();
    const [status, setStatus] = useState<Status>(initialStatus ?? 'loading');
    const [components, setComponents] = useState<ServiceComponents | null>(
        initialComponents ?? null,
    );

    useEffect(() => {
        let cancelled = false;
        fetch('/api/backend-status', { cache: 'no-store' })
            .then(async (res) => {
                const body = await res.json().catch(() => null) as {
                    status?: unknown;
                    components?: unknown;
                } | null;
                if (cancelled) return;
                if (body?.status === 'ok' || body?.status === 'degraded' || body?.status === 'down') {
                    setStatus(body.status);
                    setComponents(parseComponents(body.components));
                } else if (res.status >= 500) {
                    // La propia sonda responde 5xx sin contrato: el
                    // servicio no está operativo, digan lo que digan
                    // los datos anteriores.
                    setStatus('down');
                    setComponents(null);
                } else {
                    setStatus('unknown');
                    setComponents(null);
                }
            })
            .catch(() => {
                if (!cancelled) {
                    setStatus('unknown');
                    setComponents(null);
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
            {components ? (
                <>
                    <h2 className="mt-6 text-sm font-semibold tracking-wide text-gray-300 uppercase">
                        {t('help.status.componentsTitle')}
                    </h2>
                    <ul className="mt-3 divide-y divide-gray-700/50">
                        {COMPONENT_ORDER.map((component) => (
                            <li
                                key={component}
                                className="flex min-h-11 items-center justify-between gap-3 py-2 text-sm"
                            >
                                <span className="text-gray-200">{componentLabel(t, component)}</span>
                                <span className="flex items-center gap-2 text-gray-400">
                                    <span
                                        aria-hidden="true"
                                        className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotClass(components[component])}`}
                                    />
                                    {componentStateLabel(t, components[component])}
                                </span>
                            </li>
                        ))}
                    </ul>
                </>
            ) : null}
        </div>
    );
}
