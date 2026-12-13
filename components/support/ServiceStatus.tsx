'use client';

import { useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import type { BackendStatus } from '@/lib/system/backend-status-probe';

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
export default function ServiceStatus({ initialStatus }: { initialStatus?: BackendStatus }) {
    const t = useT();
    const [status, setStatus] = useState<Status>(initialStatus ?? 'loading');

    useEffect(() => {
        let cancelled = false;
        fetch('/api/backend-status', { cache: 'no-store' })
            .then(async (res) => {
                const body = await res.json().catch(() => null) as { status?: unknown } | null;
                if (cancelled) return;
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
    const dot = status === 'ok' ? 'bg-teal-400'
        : status === 'degraded' ? 'bg-amber-400'
        : status === 'down' ? 'bg-red-400' : 'bg-gray-500';

    return (
        <p role="status" className="flex items-center gap-3 text-base text-gray-200">
            <span aria-hidden="true" className={`inline-block h-3 w-3 rounded-full ${dot}`} />
            {label}
        </p>
    );
}
