'use client';

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';

import { ANALYTICS_OPT_OUT_KEY } from '@/lib/analytics/aggregate';

/**
 * Beacon de analítica agregada. Solo se monta si el build trae
 * NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED=true (ver app/layout.tsx) y el
 * servidor además exige ANALYTICS_AGGREGATE_ENABLED=true para guardar.
 *
 * Respeta, en este orden: opt-out del usuario (localStorage, conmutable
 * en /security), Global Privacy Control y Do Not Track. Manda solo
 * {event, path}; el servidor reduce la ruta a bucket grueso y no guarda
 * IP, usuario ni user-agent. Sin cookies de seguimiento.
 */
export default function AnalyticsBeacon() {
    const pathname = usePathname();

    useEffect(() => {
        if (!pathname) return;
        try {
            if (window.localStorage.getItem(ANALYTICS_OPT_OUT_KEY) === '1') return;
        } catch {
            return;
        }
        const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
        if (nav.globalPrivacyControl) return;
        if (navigator.doNotTrack === '1') return;
        const payload = JSON.stringify({ event: 'page_view', path: pathname });
        if (navigator.sendBeacon) {
            navigator.sendBeacon('/api/analytics', new Blob([payload], { type: 'application/json' }));
        } else {
            void fetch('/api/analytics', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: payload,
                keepalive: true,
            }).catch(() => undefined);
        }
    }, [pathname]);

    return null;
}
