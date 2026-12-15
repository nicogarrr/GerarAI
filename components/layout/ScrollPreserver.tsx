'use client';

import { usePathname, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useRef } from 'react';

import { readScrollMemory, rememberScroll, restoreStep, writeScrollMemory } from '@/lib/nav/scroll-memory';

function sessionStore(): Storage | null {
    try {
        return window.sessionStorage;
    } catch {
        return null;
    }
}

function maxScrollY(): number {
    const doc = document.scrollingElement ?? document.documentElement;
    return Math.max(0, doc.scrollHeight - window.innerHeight);
}

const SCROLL_WRITE_DEBOUNCE_MS = 150;

function extractPageParam(queryString: string): string | null {
    const params = new URLSearchParams(queryString);
    return params.get('page') ?? params.get('pagina');
}

function pageParamChanged(currentSearch: string, href: string): boolean {
    const qIdx = href.indexOf('?');
    if (qIdx < 0) return extractPageParam(currentSearch) !== null;
    const hashIdx = href.indexOf('#', qIdx);
    const nextSearch = hashIdx >= 0 ? href.slice(qIdx + 1, hashIdx) : href.slice(qIdx + 1);
    return extractPageParam(currentSearch) !== extractPageParam(nextSearch);
}

function navigationType(): string | undefined {
    try {
        const entry = performance.getEntriesByType?.('navigation')?.[0] as PerformanceNavigationTiming | undefined;
        return entry?.type;
    } catch {
        return undefined;
    }
}

/**
 * Posición de scroll en la app, en dos casos:
 *
 * 1. Navegaciones dentro de la MISMA página (pestañas `?view=`, `?tab=`...).
 *    `Link scroll={false}` evita que Next suba al inicio, pero no basta:
 *    mientras la vista nueva renderiza, el segmento muestra su `loading.tsx`
 *    (min-h-screen), el documento colapsa a la altura del viewport y el
 *    PROPIO NAVEGADOR clampa scrollY a 0. Se captura scrollY en el
 *    pointerdown del enlace y se restaura cuando cambia la URL.
 *
 * 2. Volver por historial («← Volver» de la app, atrás/adelante del navegador,
 *    recarga): se vuelve a la posición en la que el usuario dejó esa URL.
 *    El navegador no sabe hacerlo con el App Router (ver
 *    lib/nav/scroll-memory.ts): guarda la posición ya recortada por la página
 *    nueva y restaura antes de que la ficha termine de llegar. Aquí se guarda
 *    la última posición de cada URL mientras el usuario hace scroll (y en el
 *    pointerdown de cualquier enlace, antes de que empiece la transición) y,
 *    al volver, se reintenta fotograma a fotograma hasta que el documento
 *    mide lo bastante y la posición aguanta. Si el usuario toca, rueda o
 *    teclea mientras tanto, manda él y se deja de restaurar.
 *
 * Navegar hacia delante a OTRA ruta no restaura nada: se arranca arriba,
 * como siempre.
 */
export function ScrollPreserver() {
    const pathname = usePathname();
    const searchParams = useSearchParams();
    const search = searchParams?.toString() ?? '';
    const navKey = search ? `${pathname}?${search}` : pathname;

    const savedRef = useRef<{ pathname: string; y: number } | null>(null);
    const firstRef = useRef(true);
    const navKeyRef = useRef(navKey);
    const searchRef = useRef(search);
    const trackingRef = useRef(true);
    const popPendingRef = useRef(false);
    const cancelRestoreRef = useRef<(() => void) | null>(null);
    const pendingWriteRef = useRef<{ key: string; y: number } | null>(null);
    const writeTimerRef = useRef<number | null>(null);

    const flushPendingWrite = useCallback((explicit?: { key: string; y: number }) => {
        if (writeTimerRef.current !== null) {
            window.clearTimeout(writeTimerRef.current);
            writeTimerRef.current = null;
        }
        const entry = explicit ?? pendingWriteRef.current;
        pendingWriteRef.current = null;
        if (!entry) return;
        const store = sessionStore();
        writeScrollMemory(store, rememberScroll(readScrollMemory(store), entry.key, entry.y));
    }, []);

    // Restauración manual: la del navegador llega antes que el contenido y
    // con la posición equivocada (y aquí se hace la buena).
    useEffect(() => {
        const history = window.history;
        if (!('scrollRestoration' in history)) return;
        const previous = history.scrollRestoration;
        history.scrollRestoration = 'manual';
        return () => {
            history.scrollRestoration = previous;
        };
    }, []);

    // Última posición de cada URL mientras se hace scroll; congelada desde
    // que empieza una navegación hasta que la URL nueva está montada.
    useEffect(() => {
        let frame = 0;
        const save = () => {
            frame = 0;
            if (!trackingRef.current) return;
            pendingWriteRef.current = { key: navKeyRef.current, y: window.scrollY };
            if (writeTimerRef.current !== null) window.clearTimeout(writeTimerRef.current);
            writeTimerRef.current = window.setTimeout(() => {
                flushPendingWrite();
            }, SCROLL_WRITE_DEBOUNCE_MS);
        };
        const onScroll = () => {
            if (!frame) frame = requestAnimationFrame(save);
        };
        const onPopState = () => {
            // La URL ya es la de destino: vuelca cualquier escritura pendiente.
            flushPendingWrite();
            const { pathname: nextPath, search: nextSearch } = window.location;
            const query = new URLSearchParams(nextSearch).toString();
            const nextKey = query ? `${nextPath}?${query}` : nextPath;
            // Atrás/adelante entre anclas no cambia la clave observada por
            // Next. El navegador gestiona el ancla; no dejamos pendiente un
            // salto que se aplicaría a la siguiente navegación normal.
            if (nextKey === navKeyRef.current) {
                if (popPendingRef.current && !cancelRestoreRef.current) trackingRef.current = true;
                popPendingRef.current = false;
                return;
            }
            trackingRef.current = false;
            popPendingRef.current = true;
        };
        const onPageHide = () => flushPendingWrite();
        const onVisibilityChange = () => {
            if (document.visibilityState === 'hidden') flushPendingWrite();
        };
        // Tocar un enlace congela la memoria (abajo); si no navega (se
        // arrastra para hacer scroll, se suelta fuera), el siguiente gesto de
        // scroll del usuario la vuelve a encender. El recorte de una
        // transición no es un gesto: no la enciende.
        const onIntent = () => {
            if (!cancelRestoreRef.current) trackingRef.current = true;
        };
        window.addEventListener('scroll', onScroll, { passive: true });
        window.addEventListener('popstate', onPopState);
        window.addEventListener('pagehide', onPageHide);
        document.addEventListener('visibilitychange', onVisibilityChange);
        for (const type of ['wheel', 'touchmove', 'keydown'] as const) {
            window.addEventListener(type, onIntent, { passive: true });
        }
        return () => {
            window.removeEventListener('scroll', onScroll);
            window.removeEventListener('popstate', onPopState);
            window.removeEventListener('pagehide', onPageHide);
            document.removeEventListener('visibilitychange', onVisibilityChange);
            for (const type of ['wheel', 'touchmove', 'keydown'] as const) {
                window.removeEventListener(type, onIntent);
            }
            if (frame) cancelAnimationFrame(frame);
            flushPendingWrite();
        };
    }, [flushPendingWrite]);

    useEffect(() => {
        const onPointerDown = (event: PointerEvent) => {
            const anchor = (event.target as HTMLElement | null)?.closest?.('a[href]');
            if (!anchor) return;
            const href = anchor.getAttribute('href') ?? '';
            if (!href.startsWith('/') || href.startsWith('//')) return;
            // Antes de la transición (y del recorte): posición real del usuario.
            cancelRestoreRef.current?.();
            flushPendingWrite({ key: navKeyRef.current, y: window.scrollY });
            trackingRef.current = false;
            // Solo enlaces internos a la misma ruta sin ancla ni cambio de página.
            if (
                (href.startsWith(pathname + '?') || href === pathname) &&
                !href.includes('#') &&
                !pageParamChanged(searchRef.current, href)
            ) {
                savedRef.current = { pathname, y: window.scrollY };
            }
        };
        document.addEventListener('pointerdown', onPointerDown, true);
        return () => document.removeEventListener('pointerdown', onPointerDown, true);
    }, [flushPendingWrite, pathname]);

    useEffect(() => {
        navKeyRef.current = navKey;
        searchRef.current = search;
        // Una restauración en curso es de la URL anterior.
        cancelRestoreRef.current?.();
        const resume = () => {
            trackingRef.current = true;
        };

        const restoreTo = (target: number) => {
            cancelRestoreRef.current?.();
            trackingRef.current = false;
            const started = performance.now();
            let stableFrames = 0;
            // El presupuesto se reinicia mientras la página siga llegando:
            // una ficha lenta (> 4 s de streaming) no pierde la posición.
            let lastMaxY = -1;
            let lastGrowthAt = started;
            let frame = 0;
            let cancelled = false;
            const stop = () => {
                if (cancelled) return;
                cancelled = true;
                cancelAnimationFrame(frame);
                for (const type of ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const) {
                    window.removeEventListener(type, stop, true);
                }
                if (cancelRestoreRef.current === stop) cancelRestoreRef.current = null;
                resume();
            };
            const tick = () => {
                if (cancelled) return;
                const now = performance.now();
                const maxY = maxScrollY();
                if (maxY > lastMaxY) {
                    lastMaxY = maxY;
                    lastGrowthAt = now;
                }
                const step = restoreStep({
                    target,
                    y: window.scrollY,
                    maxY,
                    stableFrames,
                    elapsedMs: now - started,
                    sinceGrowthMs: now - lastGrowthAt,
                });
                if (step.kind !== 'scroll') {
                    stop();
                    return;
                }
                stableFrames = step.stableFrames;
                if (Math.abs(window.scrollY - step.to) > 1) window.scrollTo(0, step.to);
                frame = requestAnimationFrame(tick);
            };
            // Si el usuario toma el control, manda él.
            for (const type of ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const) {
                window.addEventListener(type, stop, { capture: true, passive: true });
            }
            cancelRestoreRef.current = stop;
            frame = requestAnimationFrame(tick);
        };

        if (firstRef.current) {
            firstRef.current = false;
            // Recarga o «atrás» que vuelve a cargar la página entera.
            const type = navigationType();
            const target = readScrollMemory(sessionStore())[navKey];
            if ((type === 'reload' || type === 'back_forward') && target && target > 0) restoreTo(target);
            return;
        }

        if (popPendingRef.current) {
            popPendingRef.current = false;
            savedRef.current = null;
            const target = readScrollMemory(sessionStore())[navKey];
            if (target && target > 0) {
                restoreTo(target);
            } else {
                resume();
            }
            return;
        }

        const saved = savedRef.current;
        savedRef.current = null;
        if (!saved || saved.pathname !== pathname || saved.y <= 0) {
            // Hacia delante a otra ruta: Next sube arriba; se vuelve a apuntar
            // tras ese salto para no guardarlo como posición de la página vieja.
            const frame = requestAnimationFrame(resume);
            return () => cancelAnimationFrame(frame);
        }
        // El contenido nuevo ya está committed: el documento vuelve a tener
        // altura y el restore no queda clampado. rAF para pintar antes.
        const frame = requestAnimationFrame(() => {
            window.scrollTo(0, saved.y);
            resume();
        });
        return () => cancelAnimationFrame(frame);
    }, [navKey, pathname]);

    useEffect(() => () => cancelRestoreRef.current?.(), []);

    return null;
}
