'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { usePathname } from 'next/navigation';
import IntentLink from '@/components/layout/IntentLink';
import { useT } from '@/lib/i18n/client';
import {
    badgeLabel,
    parseOpenAlertsCount,
    severitySummary,
    type OpenAlertsCount,
} from '@/lib/alerts/badge';

const SEVERITY_KEYS = {
    critical: 'alerts.triggered.groupSeverityCritical',
    high: 'alerts.triggered.groupSeverityHigh',
    medium: 'alerts.triggered.groupSeverityMedium',
    low: 'alerts.triggered.groupSeverityLow',
    info: 'alerts.triggered.groupSeverityInfo',
} as const;

/**
 * Campana con badge de alertas abiertas por severidad. El conteo viene de
 * /api/alerts/badge (backend, sin cargar filas); sin dato válido no se
 * pinta badge: nunca un 0 ni un número inventado. Se refresca al volver a
 * la pestaña y cada minuto con la pestaña visible.
 */
export default function HeaderAlertsLink({ label }: { label: string }) {
    const t = useT();
    const current = usePathname() === '/alerts';
    const [count, setCount] = useState<OpenAlertsCount | null>(null);
    const inFlight = useRef(false);

    const refresh = useCallback(async () => {
        if (inFlight.current) return;
        inFlight.current = true;
        try {
            const res = await fetch('/api/alerts/badge', { cache: 'no-store' });
            if (!res.ok) return;
            const body = (await res.json()) as { data?: unknown; error?: string | null };
            if (body.error) return;
            setCount(parseOpenAlertsCount(body.data));
        } catch {
            // Sin red no se afirma nada: se conserva el último conteo válido.
        } finally {
            inFlight.current = false;
        }
    }, []);

    useEffect(() => {
        queueMicrotask(() => void refresh());
        const onVisible = () => {
            if (document.visibilityState === 'visible') void refresh();
        };
        const timer = window.setInterval(onVisible, 60_000);
        document.addEventListener('visibilitychange', onVisible);
        window.addEventListener('focus', onVisible);
        return () => {
            window.clearInterval(timer);
            document.removeEventListener('visibilitychange', onVisible);
            window.removeEventListener('focus', onVisible);
        };
    }, [refresh]);

    const badge = badgeLabel(count);
    const summary = count && count.open > 0
        ? severitySummary(count, (severity) => t(SEVERITY_KEYS[severity]))
        : null;
    const ariaLabel = summary
        ? t('shell.header.alertsOpen', { label, count: count?.open ?? 0, summary })
        : label;

    return (
        <IntentLink
            href="/alerts"
            aria-current={current ? 'page' : undefined}
            aria-label={ariaLabel}
            title={ariaLabel}
            className="relative flex h-11 w-11 items-center justify-center rounded-lg border border-transparent text-gray-400 transition-colors hover:border-gray-700/70 hover:bg-surface-2/80 hover:text-teal-300 aria-[current=page]:border-gray-700/70 aria-[current=page]:bg-surface-2 aria-[current=page]:text-gray-100"
        >
            <Bell aria-hidden="true" className="h-5 w-5" />
            {badge ? (
                <span
                    aria-hidden="true"
                    data-testid="alerts-badge"
                    className={`absolute -right-0.5 -top-0.5 inline-flex min-h-5 min-w-5 items-center justify-center rounded-full px-1 text-[11px] font-semibold leading-none tabular-nums ${
                        count && count.critical > 0
                            ? 'bg-red-600 text-white'
                            : count && count.high > 0
                              ? 'bg-teal-600 text-white'
                              : 'bg-gray-700 text-gray-100'
                    }`}
                >
                    {badge}
                </span>
            ) : null}
        </IntentLink>
    );
}
