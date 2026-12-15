'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';

import { usePrivateViewCache, usePrivateViewUserId } from '@/components/PrivateViewCacheScope';
import { DegradedState } from '@/components/ui/degraded-state';
import { StaleDataBanner } from '@/components/ui/stale-data-banner';
import { useFormat, useT } from '@/lib/i18n/client';
import {
    classifyScreenState,
    isLastGoodSnapshot,
    lastGoodKey,
    lastGoodRouteEvidence,
    sanitizeSnapshotHtml,
    screenForPathname,
    shouldSaveSnapshot,
    shouldServeSnapshot,
    LAST_GOOD_TIMEOUT_MS,
    LAST_GOOD_TTL_MS,
    MAX_LAST_GOOD_HTML_CHARS,
    type LastGoodSnapshot,
    type ScreenState,
} from '@/lib/cache/last-good';

/**
 * Último dato bueno de las pantallas motor (registro en
 * lib/cache/last-good.ts), montado una vez en el layout autenticado.
 *
 * - Pantalla buena y completa: se guarda una instantánea saneada y de
 *   solo lectura en la memoria privada del usuario (nunca en disco del
 *   navegador; se revoca al cerrar sesión).
 * - Pantalla caída, vacía o en carga vencido el plazo corto: se sirve
 *   esa instantánea con su fecha y reintento con estado, en vez del
 *   error o el blanco. La vista viva queda montada y oculta para que el
 *   reintento automático existente la recupere en cuanto el motor
 *   vuelva; al volver el dato bueno, la copia se retira sola.
 * - Sin copia guardada: se pinta lo de siempre (error con reintento) y,
 *   si la carga vence el plazo sin resolver, un aviso accionable.
 * - Rutas fuera del registro (cartera, alertas, DCA, calendario,
 *   acciones corporativas, impuestos…): hijos tal cual, sin envoltorio.
 */

type RetryState = 'idle' | 'retrying' | 'still-down';

/** Techo conjunto de copias en la pestaña; se expulsa la más vieja. */
const MAX_SNAPSHOTS = 10;
const MAX_SNAPSHOT_BYTES = 4_000_000;
const captured = new Map<string, { uid: string; size: number }>();

function readLiveText(node: HTMLElement): string {
    // textContent, no innerText: mientras se sirve la copia la vista viva
    // está oculta y innerText devolvería vacío aunque ya haya datos.
    const clone = node.cloneNode(true) as HTMLElement;
    clone.querySelectorAll('script, style, noscript, [data-last-good-ui]').forEach((el) => el.remove());
    return clone.textContent ?? '';
}

function readLiveState(node: HTMLElement, text: string): ScreenState {
    return classifyScreenState({
        text,
        hasBackendOffline: Boolean(node.querySelector('[data-backend-offline]')),
        hasAlert: Boolean(node.querySelector('[role="alert"]')),
        isBusy: Boolean(node.querySelector('[aria-busy="true"], [data-loading]')),
        isPageBusy: Boolean(node.querySelector('main[aria-busy="true"], [role="main"][aria-busy="true"]')),
    });
}

export function LastGoodScreen({ children }: { children: ReactNode }) {
    const pathname = usePathname();
    const router = useRouter();
    const t = useT();
    const f = useFormat();
    const cache = usePrivateViewCache();
    const userId = usePrivateViewUserId();
    const params = useSearchParams();
    const isScreener = pathname === '/screener';
    const [legacySearch, setLegacySearch] = useState(() =>
        typeof window === 'undefined' ? '' : window.location.search,
    );
    const query = isScreener ? params?.toString() : '';
    const screenerSearch = query ? `?${query}` : '';
    const search = isScreener ? screenerSearch : legacySearch;
    const screen = screenForPathname(pathname, search);
    const route = pathname ? `${pathname}${search}` : '';
    const routeEvidence = isScreener ? lastGoodRouteEvidence(pathname, params?.entries() ?? []) : '';

    const [fallback, setServing] = useState<LastGoodSnapshot | null>(null);
    // No muestres la copia de la URL anterior ni siquiera antes de que
    // el efecto de navegación limpie el estado.
    const serving = !isScreener || fallback?.route === route ? fallback : null;
    const [screenState, setScreenState] = useState<ScreenState>('loading');
    const [retryState, setRetryState] = useState<RetryState>('idle');
    const [loadTimedOut, setLoadTimedOut] = useState(false);

    const liveRef = useRef<HTMLDivElement | null>(null);
    const stateRef = useRef<ScreenState>('loading');
    const timedOutRef = useRef(false);
    const lastCapturedHtml = useRef('');
    const captureTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const retryTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const loadTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const evaluateRef = useRef<() => void>(() => undefined);
    const screenerWasFiltered = useRef(false);

    const readSnapshot = useCallback((): LastGoodSnapshot | null => {
        if (!screen || !cache || !userId) return null;
        const value = cache.read(lastGoodKey(screen, route), userId);
        return isLastGoodSnapshot(value) && value.screen === screen && value.route === route
            && Date.parse(value.savedAt) + LAST_GOOD_TTL_MS > Date.now()
            ? value
            : null;
    }, [cache, route, screen, userId]);

    const capture = useCallback(() => {
        const node = liveRef.current;
        if (!node || !screen || !cache || !userId) return;
        // Una query nueva no prueba que ya llegaron sus filas. Sin sello
        // del resultado, no guardes vistas filtradas ni el regreso sin query.
        if (isScreener) {
            const evidence = node.querySelector('[data-last-good-route]');
            if (evidence) {
                if (evidence.getAttribute('data-last-good-route') !== routeEvidence) return;
            } else if (search || screenerWasFiltered.current) {
                return;
            }
        }
        const text = readLiveText(node);
        const state = readLiveState(node, text);
        if (!shouldSaveSnapshot(state)) return;
        const html = sanitizeSnapshotHtml(node.innerHTML, document);
        if (!html || html.length > MAX_LAST_GOOD_HTML_CHARS) return;
        if (html === lastCapturedHtml.current && readSnapshot()) return;
        const snapshot: LastGoodSnapshot = {
            v: 1,
            screen,
            route,
            savedAt: new Date().toISOString(),
            html,
            textLength: text.replace(/\s+/g, ' ').trim().length,
        };
        if (!isLastGoodSnapshot(snapshot)) return;
        const key = lastGoodKey(screen, route);
        cache.write(key, userId, snapshot, LAST_GOOD_TTL_MS);
        lastCapturedHtml.current = html;
        captured.delete(key);
        captured.set(key, { uid: userId, size: html.length });
        let total = 0;
        for (const entry of captured.values()) total += entry.size;
        while (captured.size > MAX_SNAPSHOTS || total > MAX_SNAPSHOT_BYTES) {
            const oldest = captured.entries().next().value as
                | [string, { uid: string; size: number }]
                | undefined;
            if (!oldest || oldest[0] === key) break;
            captured.delete(oldest[0]);
            total -= oldest[1].size;
            if (oldest[1].uid === userId) {
                cache.remove(oldest[0] as `last-good:${string}`, userId);
            }
        }
    }, [cache, isScreener, readSnapshot, route, routeEvidence, screen, search, userId]);

    const clearLoadDeadline = useCallback(() => {
        if (loadTimer.current !== null) clearTimeout(loadTimer.current);
        loadTimer.current = null;
    }, []);

    const startLoadDeadline = useCallback(() => {
        if (loadTimer.current !== null || timedOutRef.current) return;
        loadTimer.current = setTimeout(() => {
            loadTimer.current = null;
            timedOutRef.current = true;
            setLoadTimedOut(true);
            evaluateRef.current();
        }, LAST_GOOD_TIMEOUT_MS);
    }, []);

    const evaluate = useCallback(() => {
        const node = liveRef.current;
        if (!node || !screen) return;
        if (!isScreener && typeof window !== 'undefined' && window.location.search !== search) {
            setLegacySearch(window.location.search);
            return;
        }
        const state = readLiveState(node, readLiveText(node));
        stateRef.current = state;
        if (state === 'loading' || state === 'empty') {
            // Una recarga espontánea en la misma URL tiene su propio plazo.
            startLoadDeadline();
        } else {
            clearLoadDeadline();
            timedOutRef.current = false;
            setLoadTimedOut(false);
        }
        setScreenState((previous) => (previous === state ? previous : state));
        if (shouldSaveSnapshot(state)) {
            // Espera a que el streaming se asiente: guardar a mitad de
            // carga dejaría una copia incompleta como «buena».
            if (captureTimer.current) clearTimeout(captureTimer.current);
            captureTimer.current = setTimeout(capture, 900);
        }
        if (shouldServeSnapshot(state, timedOutRef.current)) {
            const snapshot = readSnapshot();
            setServing((previous) =>
                snapshot && previous?.route === snapshot.route && previous.savedAt === snapshot.savedAt
                    ? previous
                    : snapshot,
            );
        } else if (state === 'good' || state === 'partial') {
            setServing(null);
            setRetryState('idle');
            if (retryTimer.current) clearTimeout(retryTimer.current);
        }
    }, [capture, clearLoadDeadline, isScreener, readSnapshot, screen, search, startLoadDeadline]);

    useEffect(() => {
        evaluateRef.current = evaluate;
    }, [evaluate]);

    // Nueva ruta: estado limpio, primera evaluación y plazo corto de carga.
    useEffect(() => {
        if (isScreener) {
            if (search) screenerWasFiltered.current = true;
        } else if (typeof window !== 'undefined' && window.location.search !== search) {
            setLegacySearch(window.location.search);
        }
        setServing(null);
        setRetryState('idle');
        timedOutRef.current = false;
        setLoadTimedOut(false);
        lastCapturedHtml.current = '';
        if (captureTimer.current) clearTimeout(captureTimer.current);
        if (retryTimer.current) clearTimeout(retryTimer.current);
        if (!screen) return;
        const first = setTimeout(() => evaluateRef.current(), 350);
        startLoadDeadline();
        return () => {
            clearTimeout(first);
            clearLoadDeadline();
        };
    }, [clearLoadDeadline, isScreener, pathname, screen, search, startLoadDeadline]);

    // La pantalla viva manda: cada cambio (streaming, refresh, caída) se
    // reclasifica con un pequeño respiro para no medir DOM a medias.
    useEffect(() => {
        const node = liveRef.current;
        if (!node || !screen || typeof MutationObserver === 'undefined') return;
        let timer: ReturnType<typeof setTimeout> | null = null;
        const observer = new MutationObserver(() => {
            if (timer) clearTimeout(timer);
            timer = setTimeout(() => evaluateRef.current(), 300);
        });
        observer.observe(node, {
            childList: true,
            subtree: true,
            characterData: true,
            attributes: true,
            // Un panel puede cambiar de estado sin reemplazar contenido. Observa
            // solo estado y procedencia de las filas, no estilos ni animaciones.
            attributeFilter: ['data-backend-offline', 'role', 'aria-busy', 'data-loading', 'data-last-good-route'],
        });
        return () => {
            observer.disconnect();
            if (timer) clearTimeout(timer);
        };
    }, [pathname, screen, screenerSearch]);

    useEffect(
        () => () => {
            if (captureTimer.current) clearTimeout(captureTimer.current);
            if (retryTimer.current) clearTimeout(retryTimer.current);
        },
        [],
    );

    const handleRetry = useCallback(() => {
        setRetryState('retrying');
        router.refresh();
        if (retryTimer.current) clearTimeout(retryTimer.current);
        retryTimer.current = setTimeout(() => {
            // Vencido el plazo corto sin dato bueno: estado accionable,
            // no un botón girando para siempre.
            if (stateRef.current !== 'good' && stateRef.current !== 'partial') {
                setRetryState('still-down');
                timedOutRef.current = true;
                setLoadTimedOut(true);
                evaluateRef.current();
            }
        }, LAST_GOOD_TIMEOUT_MS);
    }, [router]);

    // El vencimiento corre aunque el motor no vuelva a mutar el DOM. Al
    // reanudar la pestaña, comprueba el plazo absoluto por si el timer se pausó.
    useEffect(() => {
        if (!serving) return;
        const expiresAt = Date.parse(serving.savedAt) + LAST_GOOD_TTL_MS;
        let timer: ReturnType<typeof setTimeout>;
        const checkExpiry = () => {
            clearTimeout(timer);
            const remaining = expiresAt - Date.now();
            if (remaining <= 0) {
                setServing((current) => (current === serving ? null : current));
            } else {
                timer = setTimeout(checkExpiry, remaining);
            }
        };
        timer = setTimeout(checkExpiry, Math.max(0, expiresAt - Date.now()));
        window.addEventListener('pageshow', checkExpiry);
        document.addEventListener('visibilitychange', checkExpiry);
        return () => {
            clearTimeout(timer);
            window.removeEventListener('pageshow', checkExpiry);
            document.removeEventListener('visibilitychange', checkExpiry);
        };
    }, [serving]);

    const servingHtml = useMemo(
        () => (serving ? sanitizeSnapshotHtml(serving.html, document) : ''),
        [serving],
    );

    if (!screen) return <>{children}</>;

    const showTimeoutBar =
        !serving && loadTimedOut && (screenState === 'loading' || screenState === 'empty');

    return (
        <div data-last-good-screen={screen}>
            {serving ? (
                <div data-last-good-ui data-testid="last-good-snapshot">
                    <StaleDataBanner
                        cachedAtText={t('ui.system.staleData', {
                            time: f.formatUserDateTime(serving.savedAt),
                        })}
                        onRetry={handleRetry}
                        retryDisabled={retryState === 'retrying'}
                        retryLabel={t('common.actions.retry')}
                    />
                    {retryState !== 'idle' ? (
                        <p className="mt-2 text-xs text-gray-400" role="status">
                            {retryState === 'retrying'
                                ? t('ui.system.autoRetryWaiting')
                                : t('ui.system.autoRetryDone')}
                        </p>
                    ) : null}
                    {/* nosemgrep: semgrep.gerarai-dangerously-set-inner-html -- instantánea del propio DOM de la pantalla, saneada al capturar y al servir (sin scripts, formularios, botones ni manejadores; ver sanitizeSnapshotHtml) y guardada solo en memoria privada del usuario. */}
                    <div
                        className="mt-4"
                        dangerouslySetInnerHTML={{ __html: servingHtml }}
                    />
                </div>
            ) : null}
            {showTimeoutBar ? (
                <div className="mb-4" data-last-good-ui data-testid="last-good-timeout">
                    <DegradedState
                        description={t('ui.system.timedOutBody', {
                            seconds: LAST_GOOD_TIMEOUT_MS / 1000,
                        })}
                        onRetry={handleRetry}
                        retryDisabled={retryState === 'retrying'}
                        retryLabel={t('common.actions.retry')}
                        title={t('ui.system.timedOutTitle')}
                    />
                    {retryState !== 'idle' ? (
                        <p className="mt-2 text-xs text-gray-400" role="status">
                            {retryState === 'retrying'
                                ? t('ui.system.autoRetryWaiting')
                                : t('ui.system.autoRetryDone')}
                        </p>
                    ) : null}
                </div>
            ) : null}
            <div
                aria-hidden={serving ? true : undefined}
                className={serving ? 'hidden' : undefined}
                ref={liveRef}
            >
                {children}
            </div>
        </div>
    );
}
