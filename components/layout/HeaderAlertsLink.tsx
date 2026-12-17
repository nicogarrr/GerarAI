'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { usePathname } from 'next/navigation';
import IntentLink from '@/components/layout/IntentLink';
import { useFormat, useT } from '@/lib/i18n/client';
import { ALERT_INBOX_COUNT, ALERT_INBOX_REFRESH } from '@/lib/alerts/inbox';
import {
    actionableCount,
    badgeLabel,
    parseOpenAlertsCount,
    type OpenAlertsCount,
} from '@/lib/alerts/badge';

/**
 * Campana con badge de alertas abiertas por severidad. El conteo viene de
 * /api/alerts/badge (backend, sin cargar filas); sin dato válido no se
 * pinta badge: nunca un 0 ni un número inventado. Se refresca al volver a
 * la pestaña y cada minuto con la pestaña visible. Mientras recalcula (o
 * si el recálculo falla de forma transitoria) se mantiene el último valor
 * bueno: borrarlo hacía parpadear/desaparecer el contador en cada
 * refresco. Solo una lectura válida lo sustituye y solo perder la sesión
 * (401/403) o una invalidación expresa de la bandeja lo retira.
 */
export default function HeaderAlertsLink({ label }: { label: string }) {
    const t = useT();
    const { formatNumber } = useFormat();
    const current = usePathname() === '/alerts';
    const [count, setCount] = useState<OpenAlertsCount | null>(null);
    // Al entrar en /alerts el último valor bueno se queda mientras la
    // bandeja calcula su total exacto y lo publica: descartarlo al
    // navegar dejaba la campana sin contador durante todo el
    // «Calculando el total…» (parpadeo al entrar y en cada recálculo).
    // La publicación de la bandeja lo sustituye en cuanto llega.
    const readVersion = useRef(0);
    const cancelRead = useRef<(() => void) | null>(null);

    const refresh = useCallback(async () => {
        if (cancelRead.current) return;
        const version = ++readVersion.current;
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 15_000);
        cancelRead.current = () => {
            window.clearTimeout(timeout);
            controller.abort();
        };
        try {
            const res = await fetch('/api/alerts/badge', { cache: 'no-store', signal: controller.signal });
            if (!res.ok) {
                // Sin sesión/permisos el conteo privado se retira; el
                // resto (429, 5xx mientras el motor recalcula…) es
                // transitorio y conserva el último valor bueno.
                if ((res.status === 401 || res.status === 403) && version === readVersion.current) {
                    setCount(null);
                }
                return;
            }
            const body = (await res.json()) as { data?: unknown; error?: string | null };
            if (version !== readVersion.current) return;
            // Error de sección (429 incluido) o desglose inválido: no es
            // un total nuevo, así que no pisa el último bueno. El sondeo
            // del minuto siguiente lo refresca; borrarlo hacía
            // desaparecer la campana mientras se recalculaba.
            if (body.error) return;
            const next = parseOpenAlertsCount(body.data);
            if (next) setCount(next);
        } catch {
            // Red caída o timeout recalculando: se mantiene el último
            // valor bueno hasta que una lectura válida lo sustituya.
        } finally {
            window.clearTimeout(timeout);
            if (version === readVersion.current) cancelRead.current = null;
        }
    }, []);

    useEffect(() => {
        let mounted = true;
        const receive = (event: Event) => {
            if (!current) return;
            readVersion.current += 1;
            cancelRead.current?.();
            cancelRead.current = null;
            setCount(parseOpenAlertsCount((event as CustomEvent<unknown>).detail));
        };
        // En /alerts gobierna su página: una petición independiente podría
        // llegar tarde y sustituir un total más reciente después de actuar.
        // Hasta que la bandeja publica su total exacto se conserva el
        // último valor bueno traído de otra página (puede diferir en uno
        // un instante, pero el contador no desaparece calculando).
        if (current) window.addEventListener(ALERT_INBOX_COUNT, receive);
        else queueMicrotask(() => { if (mounted) void refresh(); });
        // El navegador puede emitir focus y visibilitychange en cualquier
        // orden, incluso tras completar la primera respuesta. Agrupar solo
        // ese retorno: el refresco posterior a una acción nunca pasa por aquí.
        let lastVisibleRefresh = -Infinity;
        const onVisible = () => {
            const now = Date.now();
            if (document.visibilityState !== 'visible' || now - lastVisibleRefresh < 1_000) return;
            lastVisibleRefresh = now;
            if (current) window.dispatchEvent(new Event(ALERT_INBOX_REFRESH));
            else void refresh();
        };
        const onOnline = () => {
            lastVisibleRefresh = -Infinity;
            onVisible();
        };
        const timer = window.setInterval(onVisible, 60_000);
        window.addEventListener('online', onOnline);
        document.addEventListener('visibilitychange', onVisible);
        window.addEventListener('focus', onVisible);
        return () => {
            mounted = false;
            readVersion.current += 1;
            cancelRead.current?.();
            cancelRead.current = null;
            window.clearInterval(timer);
            window.removeEventListener('online', onOnline);
            document.removeEventListener('visibilitychange', onVisible);
            window.removeEventListener('focus', onVisible);
            window.removeEventListener(ALERT_INBOX_COUNT, receive);
        };
    }, [current, refresh]);

    const badge = badgeLabel(count);
    const ariaLabel = count
        ? t('shell.header.alertsOpen', {
            label, pending: formatNumber(actionableCount(count)), count: formatNumber(count.open),
        })
        : label;

    return (
        <IntentLink href="/alerts" aria-current={current ? 'page' : undefined}
            aria-label={ariaLabel}
            title={ariaLabel}
            className="relative flex h-11 w-11 items-center justify-center rounded-lg border border-transparent text-gray-400 transition-colors hover:border-gray-700/70 hover:bg-surface-2/80 hover:text-teal-300 aria-[current=page]:border-gray-700/70 aria-[current=page]:bg-surface-2 aria-[current=page]:text-gray-100"
        >
            <Bell aria-hidden="true" className={badge ? 'h-5 w-5 translate-y-2' : 'h-5 w-5'} />
            {badge ? (
                <span
                    aria-hidden="true"
                    data-testid="alerts-badge"
                    className={`absolute right-0 -top-0.5 inline-flex min-h-5 min-w-5 items-center justify-center rounded-full px-1 text-xs font-semibold leading-none tabular-nums ${
                        count && count.critical > 0 ? 'bg-red-700 text-white' : 'bg-teal-700 text-white'
                    }`}
                >
                    {badge}
                </span>
            ) : null}
        </IntentLink>
    );
}
