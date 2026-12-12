'use client';

import { useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';

type Status = 'loading' | 'ok' | 'degraded' | 'down' | 'unknown';

/**
 * Estado público del servicio: lee la sonda ya existente
 * (/api/backend-status, cacheada 5 s en servidor) y la traduce a lenguaje
 * llano. Sin datos internos: solo operativo/degradado/caído.
 */
export default function ServiceStatus() {
    const t = useT();
    const [status, setStatus] = useState<Status>('loading');

    useEffect(() => {
        let cancelled = false;
        fetch('/api/backend-status', { cache: 'no-store' })
            .then(async (res) => {
                const body = await res.json().catch(() => null) as { status?: unknown } | null;
                if (cancelled) return;
                if (body?.status === 'ok') setStatus('ok');
                else if (body?.status === 'degraded') setStatus('degraded');
                else if (body?.status === 'down' || res.status === 503) setStatus('down');
                else setStatus('unknown');
            })
            .catch(() => {
                if (!cancelled) setStatus('unknown');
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
