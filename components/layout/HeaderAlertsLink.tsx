'use client';

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Bell } from 'lucide-react';
import { usePathname } from 'next/navigation';
import IntentLink from '@/components/layout/IntentLink';
import { useFormat, useT } from '@/lib/i18n/client';
import { ALERT_INBOX_COUNT, ALERT_INBOX_REFRESH, ALERTS_READ_TIMEOUT_MS } from '@/lib/alerts/inbox';
import {
    actionableCount,
    badgeLabel,
    parseOpenAlertsCount,
    type OpenAlertsCount,
} from '@/lib/alerts/badge';

const STORAGE_PREFIX = 'gerarai:alerts-badge:';
/** El último valor bueno solo se repinta al recargar si es reciente. */
const STORED_COUNT_TTL_MS = 30 * 60_000;
/** Reintento corto tras un fallo transitorio, sin esperar al minuto. */
const RETRY_MS = 8_000;
const MAX_QUICK_RETRIES = 2;
/** En /inicio el dato de la campana llega desde /api/home/alerts; si no llega
 *  a tiempo (sección oculta o lente), se lanza el GET de respaldo pasado este plazo. */
const HOME_BADGE_FALLBACK_MS = 3_500;

/**
 * Último conteo bueno de ESTE usuario en esta pestaña. Al recargar, el
 * estado nacía en null y la campana quedaba sin contador hasta que el
 * fetch respondía —o hasta el sondeo del minuto si ese primer fetch
 * fallaba—: el badge «desaparecía» en el primer pintado aunque el
 * conteo se conocía segundos antes. La clave lleva el usuario para no
 * enseñar el conteo de otra cuenta en un navegador compartido, y solo
 * se repinta si es reciente; la lectura fresca lo sustituye enseguida.
 */
function readStoredCount(userId: string | undefined): OpenAlertsCount | null {
    if (!userId) return null;
    try {
        const raw = window.sessionStorage.getItem(`${STORAGE_PREFIX}${userId}`);
        if (!raw) return null;
        const stored = JSON.parse(raw) as { count?: unknown; at?: unknown };
        return typeof stored.at === 'number' && Number.isFinite(stored.at)
            && Date.now() - stored.at <= STORED_COUNT_TTL_MS
            ? parseOpenAlertsCount(stored.count) : null;
    } catch {
        return null;
    }
}

// Sólo se consulta el snapshot al entrar: las siguientes actualizaciones
// las publica el gestor o las recibe el fetch, por la vía de applyCount.
const subscribeStoredCount = () => () => {};
const serverStoredCount = () => null;

function writeStoredCount(userId: string | undefined, count: OpenAlertsCount | null) {
    if (!userId) return;
    try {
        if (count) {
            window.sessionStorage.setItem(
                `${STORAGE_PREFIX}${userId}`,
                JSON.stringify({ count, at: Date.now() }),
            );
        } else {
            window.sessionStorage.removeItem(`${STORAGE_PREFIX}${userId}`);
        }
    } catch { /* sin storage, el último valor bueno vive en memoria */ }
}

/**
 * Campana con badge de alertas abiertas por severidad. El conteo viene de
 * /api/alerts/badge (backend, sin cargar filas); sin dato válido no se
 * pinta badge: nunca un 0 ni un número inventado. Se refresca al volver a
 * la pestaña y cada minuto con la pestaña visible. Mientras recalcula (o
 * si el recálculo falla de forma transitoria) se mantiene el último valor
 * bueno —también tras recargar, desde sessionStorage por usuario—:
 * borrarlo hacía parpadear/desaparecer el contador en cada refresco y en
 * el primer pintado. Solo una lectura válida lo sustituye y solo perder
 * la sesión (401/403) o una invalidación expresa de la bandeja lo retira.
 * La fuente es única: el mismo desglose que publica la bandeja en
 * /alerts es el que se guarda y se repinta fuera de ella; dentro de
 * /alerts la campana lee ese mismo open-count hasta que la bandeja
 * publica, para no quedar sin contador si su lectura tarda o falla.
 */
type HeaderAlertsLinkProps = { label: string; userId?: string };

export default function HeaderAlertsLink(props: HeaderAlertsLinkProps) {
    // El layout puede seguir montado al cambiar de sesión. La identidad
    // delimita el estado, las lecturas en vuelo y el presupuesto de reintentos:
    // ni el número visible ni el nombre accesible pasan a la otra cuenta.
    return <AccountAlertsLink key={props.userId === undefined ? 'anonymous' : `account:${props.userId}`} {...props} />;
}

function AccountAlertsLink({ label, userId }: HeaderAlertsLinkProps) {
    const t = useT();
    const { formatNumber } = useFormat();
    const pathname = usePathname();
    const current = pathname === '/alerts';
    const onHome = pathname === '/inicio';
    // undefined = aún sin lectura viva (manda la copia guardada);
    // null = conteo retirado expresamente (401 o publicación nula),
    // que también debe ocultar la copia guardada.
    const [liveCount, setCount] = useState<OpenAlertsCount | null | undefined>(undefined);
    // Instancia nueva por cuenta: el TTL gobierna la admisión de la copia,
    // no los siguientes renders mientras llega el primer dato vivo. En SSR
    // e hidratación la lectura del navegador sigue fuera del servidor.
    const [getStoredCount] = useState(() => {
        let admitted: OpenAlertsCount | null | undefined;
        return () => {
            if (admitted === undefined) admitted = readStoredCount(userId);
            return admitted;
        };
    });
    const storedCount = useSyncExternalStore(subscribeStoredCount, getStoredCount, serverStoredCount);
    const count = liveCount === undefined ? storedCount : liveCount;
    // Al entrar en /alerts el último valor bueno se queda mientras la
    // bandeja calcula su total exacto y lo publica: descartarlo al
    // navegar dejaba la campana sin contador durante todo el
    // «Calculando el total…» (parpadeo al entrar y en cada recálculo).
    // La publicación de la bandeja lo sustituye en cuanto llega.
    const readVersion = useRef(0);
    // En /alerts la bandeja manda en cuanto publica su total; hasta
    // entonces la campana lee el mismo open-count por su cuenta. Sin
    // esto, aterrizar o recargar en /alerts sin copia guardada dejaba
    // la campana sin contador durante todo el cálculo de la bandeja
    // —y para siempre si esa lectura fallaba o quedaba sin verificar—,
    // aunque el total ya existía en el backend y la lista lo enseñaba.
    const inboxPublished = useRef(false);
    const cancelRead = useRef<(() => void) | null>(null);
    const retryTimer = useRef<number | null>(null);
    const quickRetries = useRef(0);
    const refreshRef = useRef<() => Promise<void>>(async () => {});

    // Todo conteo que se pinta pasa por aquí: memoria y copia de la
    // pestaña nunca divergen, venga del fetch o de la bandeja.
    const applyCount = useCallback((next: OpenAlertsCount | null) => {
        setCount(next);
        writeStoredCount(userId, next);
    }, [userId]);

    const scheduleQuickRetry = useCallback(() => {
        if (quickRetries.current >= MAX_QUICK_RETRIES || retryTimer.current !== null) return;
        quickRetries.current += 1;
        retryTimer.current = window.setTimeout(() => {
            retryTimer.current = null;
            void refreshRef.current();
        }, RETRY_MS);
    }, []);

    const refresh = useCallback(async () => {
        if (cancelRead.current) return;
        const version = ++readVersion.current;
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), ALERTS_READ_TIMEOUT_MS);
        cancelRead.current = () => {
            window.clearTimeout(timeout);
            controller.abort();
        };
        try {
            const res = await fetch('/api/alerts/badge', { cache: 'no-store', signal: controller.signal });
            if (!res.ok) {
                // Sin sesión/permisos el conteo privado se retira; el
                // resto (5xx mientras el motor recalcula…) es transitorio
                // y conserva el último valor bueno, con reintento corto.
                // Un 429 no se reintenta antes de su ventana: lo refresca
                // el sondeo del minuto.
                if (version === readVersion.current) {
                    if (res.status === 401 || res.status === 403) applyCount(null);
                    else if (res.status !== 429) scheduleQuickRetry();
                }
                return;
            }
            const body = (await res.json()) as { data?: unknown; error?: string | null };
            if (version !== readVersion.current) return;
            // Error de sección o desglose inválido: no es un total nuevo,
            // así que no pisa el último bueno; borrarlo hacía
            // desaparecer la campana mientras se recalculaba. Salvo
            // límite de peticiones, un reintento corto lo recupera sin
            // esperar al minuto (en el primer pintado no había nada que
            // conservar y el badge tardaba un minuto en aparecer).
            if (body.error) {
                if (body.error !== 'ui.sectionError.rateLimit') scheduleQuickRetry();
                return;
            }
            const next = parseOpenAlertsCount(body.data);
            if (next) {
                quickRetries.current = 0;
                applyCount(next);
            } else {
                scheduleQuickRetry();
            }
        } catch {
            // Red caída o timeout recalculando: se mantiene el último
            // valor bueno hasta que una lectura válida lo sustituya.
            if (version === readVersion.current) scheduleQuickRetry();
        } finally {
            window.clearTimeout(timeout);
            if (version === readVersion.current) cancelRead.current = null;
        }
    }, [applyCount, scheduleQuickRetry]);

    useEffect(() => {
        refreshRef.current = refresh;
    }, [refresh]);

    useEffect(() => {
        let mounted = true;
        let homeFallbackTimer: number | null = null;
        const listenInbox = current || onHome;
        const clearHomeFallback = () => {
            if (homeFallbackTimer !== null) {
                window.clearTimeout(homeFallbackTimer);
                homeFallbackTimer = null;
            }
        };
        const receive = (event: Event) => {
            if (!listenInbox) return;
            const parsed = parseOpenAlertsCount((event as CustomEvent<unknown>).detail);
            if (!current && !parsed) return;
            // La bandeja (o /api/home/alerts en /inicio) publica: su total
            // manda y la lectura de la campana en vuelo o pendiente se cancela.
            inboxPublished.current = true;
            clearHomeFallback();
            readVersion.current += 1;
            cancelRead.current?.();
            cancelRead.current = null;
            quickRetries.current = 0;
            applyCount(parsed);
        };
        if (listenInbox) window.addEventListener(ALERT_INBOX_COUNT, receive);
        inboxPublished.current = false;
        if (onHome) {
            homeFallbackTimer = window.setTimeout(() => {
                homeFallbackTimer = null;
                if (mounted && !inboxPublished.current) void refresh();
            }, HOME_BADGE_FALLBACK_MS);
        } else {
            // Fuera de /alerts (y /inicio) y dentro hasta que la bandeja publica:
            // la misma lectura del open-count.
            queueMicrotask(() => { if (mounted && !inboxPublished.current) void refresh(); });
        }
        // El navegador puede emitir focus y visibilitychange en cualquier
        // orden, incluso tras completar la primera respuesta. Agrupar solo
        // ese retorno: el refresco posterior a una acción nunca pasa por aquí.
        let lastVisibleRefresh = -Infinity;
        const onVisible = () => {
            const now = Date.now();
            if (document.visibilityState !== 'visible' || now - lastVisibleRefresh < 1_000) return;
            lastVisibleRefresh = now;
            if (current) {
                window.dispatchEvent(new Event(ALERT_INBOX_REFRESH));
                // Si la bandeja aún no ha publicado (carga lenta o
                // fallida), el sondeo también refresca la campana: si
                // no, su total quedaba congelado o ausente hasta que
                // la bandeja acertara a publicar.
                if (!inboxPublished.current) void refresh();
            } else void refresh();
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
            clearHomeFallback();
            readVersion.current += 1;
            cancelRead.current?.();
            cancelRead.current = null;
            if (retryTimer.current !== null) window.clearTimeout(retryTimer.current);
            retryTimer.current = null;
            window.clearInterval(timer);
            window.removeEventListener('online', onOnline);
            document.removeEventListener('visibilitychange', onVisible);
            window.removeEventListener('focus', onVisible);
            window.removeEventListener(ALERT_INBOX_COUNT, receive);
        };
    }, [applyCount, current, onHome, refresh]);

    const badge = badgeLabel(count);
    // Concordancia por cifra: «1 eventos por revisar de 1 eventos
    // abiertos» salía con un solo evento crítico. Cada mitad elige su
    // singular/plural (pending puede ser 1 con total mayor, y 0 con
    // total 1), como rulesActiveOne/Other en Inicio.
    const pending = count ? actionableCount(count) : 0;
    const ariaLabel = count
        ? `${t(pending === 1 ? 'shell.header.alertsOpenPendingOne' : 'shell.header.alertsOpenPendingOther', {
            label, pending: formatNumber(pending),
        })} ${t(count.open === 1 ? 'shell.header.alertsOpenTotalOne' : 'shell.header.alertsOpenTotalOther', {
            count: formatNumber(count.open),
        })}`
        : label;

    return (
        <IntentLink href="/alerts" aria-current={current ? 'page' : undefined}
            aria-label={ariaLabel}
            title={ariaLabel}
            className="relative flex h-11 w-11 items-center justify-center rounded-lg border border-transparent text-foreground transition-colors hover:border-theme-separator/70 hover:bg-surface-2/80 hover:text-accent-ink aria-[current=page]:border-theme-separator/70 aria-[current=page]:bg-surface-2 aria-[current=page]:text-ink-heading"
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
