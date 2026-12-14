'use client';

import { useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import type { BackendStatus } from '@/lib/system/backend-status-probe';
import type { BackendComponents, ComponentState } from '@/lib/system/backend-status-probe';

type Status = 'loading' | BackendStatus | 'unknown';

/**
 * Estado público del servicio: traduce la sonda a lenguaje llano. Sin
 * datos internos: solo operativo/degradado/caído.
 *
 * `initialStatus` viene resuelto del servidor (/estado espera la sonda
 * compartida), así el primer pintado ya dice el estado real en vez de
 * «Comprobando…». Al montar se refresca contra /api/backend-status
 * (cacheada 5 s en servidor) por si el estado cambió tras el SSR; si el
 * refresco falla, se conserva el estado del servidor en vez de degradar
 * a «desconocido» lo que el servidor sí supo.
 */
const COMPONENT_KEYS = ['web', 'engine', 'database', 'schema', 'scheduler'] as const;
const COMPONENT_STATES: ReadonlySet<string> = new Set(['ok', 'degraded', 'down', 'unknown']);

function parseComponents(value: unknown): BackendComponents | null {
    if (typeof value !== 'object' || value === null) return null;
    const raw = value as Record<string, unknown>;
    const pick = (key: (typeof COMPONENT_KEYS)[number]): ComponentState =>
        typeof raw[key] === 'string' && COMPONENT_STATES.has(raw[key])
            ? (raw[key] as ComponentState)
            : 'unknown';
    return { web: pick('web'), engine: pick('engine'), database: pick('database'), schema: pick('schema'), scheduler: pick('scheduler') };
}

export default function ServiceStatus({ initialStatus, initialComponents }: { initialStatus?: BackendStatus; initialComponents?: BackendComponents }) {
    const t = useT();
    const [status, setStatus] = useState<Status>(initialStatus ?? 'loading');
    const [components, setComponents] = useState<BackendComponents | null>(initialComponents ?? null);

    useEffect(() => {
        let cancelled = false;
        fetch('/api/backend-status', { cache: 'no-store' })
            .then(async (res) => {
                const body = await res.json().catch(() => null) as { status?: unknown; components?: unknown } | null;
                if (cancelled) return;
                const fresh = parseComponents(body?.components);
                if (fresh) setComponents(fresh);
                if (body?.status === 'ok') setStatus('ok');
                else if (body?.status === 'degraded') setStatus('degraded');
                else if (body?.status === 'down' || res.status === 503) setStatus('down');
                else if (!initialStatus) setStatus('unknown');
            })
            .catch(() => {
                if (!cancelled && !initialStatus) setStatus('unknown');
            });
        return () => { cancelled = true; };
    }, [initialStatus]);

    const label = {
        loading: t('help.status.loading'),
        ok: t('help.status.ok'),
        degraded: t('help.status.degraded'),
        down: t('help.status.down'),
        unknown: t('help.status.unknown'),
    }[status];
    const dotFor = (state: Status | ComponentState) => state === 'ok' ? 'bg-teal-400'
        : state === 'degraded' ? 'bg-amber-400'
        : state === 'down' ? 'bg-red-400' : 'bg-gray-500';
    // Claves explícitas (no dinámicas) para que check-i18n vea el uso.
    const componentLabel = (key: (typeof COMPONENT_KEYS)[number]) => ({
        web: t('help.status.components.web'),
        engine: t('help.status.components.engine'),
        database: t('help.status.components.database'),
        schema: t('help.status.components.schema'),
        scheduler: t('help.status.components.scheduler'),
    })[key];
    const stateLabel = (state: ComponentState) => ({
        ok: t('help.status.stateOk'),
        degraded: t('help.status.stateDegraded'),
        down: t('help.status.stateDown'),
        unknown: t('help.status.stateUnknown'),
    })[state];

    return (
        <div>
            <p role="status" className="flex items-center gap-3 text-base text-gray-200">
                <span aria-hidden="true" className={`inline-block h-3 w-3 shrink-0 rounded-full ${dotFor(status)}`} />
                {label}
            </p>
            {components ? (
                <ul className="mt-5 divide-y divide-gray-700/50 border-t border-gray-700/50">
                    {COMPONENT_KEYS.map((key) => (
                        <li key={key} className="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                            <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${dotFor(components[key])}`} />
                            <span className="font-medium text-gray-200">{componentLabel(key)}</span>
                            <span className="ml-auto text-gray-400">{stateLabel(components[key])}</span>
                        </li>
                    ))}
                </ul>
            ) : null}
        </div>
    );
}
