"use client"

import dynamic from 'next/dynamic';
import { useT } from "@/lib/i18n/client";
import { useEffect, useId, useRef, useSyncExternalStore } from "react"
import { Search } from "lucide-react";
import {
    subscribeSearchCommand,
    getSearchCommandSnapshot,
    registerSearchCommandInstance,
    ensureSearchCommandShortcutListener,
    openSearchCommand,
} from "@/lib/search/search-command-store";
import { warmPopularStocks } from "@/lib/popular-stocks-loader";
import { consumeEarlySearchOpen } from "@/lib/early-open";
import { fetchPopularStocks } from "@/lib/search/popular-stocks-fetch";

// La paleta (cmdk + Finnhub, ~42 KB gzip) solo se descarga al abrir el
// buscador: antes viajaba en el bundle inicial de TODAS las páginas
// autenticadas porque Header la importaba en estático. El gatillo, el atajo
// Ctrl+K y el owner único (lib/search/search-command-store) se quedan aquí,
// eager, para que el atajo funcione desde el primer pintado. Se precarga al
// pulsar (pointerdown llega antes que click), así la primera apertura no
// nota la descarga.
const SearchCommandDialog = dynamic(() => import('@/components/SearchCommandDialog'), {
    loading: () => null,
});
const preloadDialog = () => void import('@/components/SearchCommandDialog');

// Calienta las populares sin abrir la paleta: la primera apertura (atajo
// Ctrl+K incluido) no espera la rafaga del proveedor (informe QA 5-dic:
// «Cargando acciones…» >12 s en la primera apertura bajo la carga del
// 03-dic). El fetcher es un módulo mínimo (fetch GET a /api/search/popular,
// sin finnhub.actions), así que el chunk eager lo importa EN ESTÁTICO y el
// calentado sale en cuanto hay intención, sin import dinámico intermedio.
// El fallo se traga: al abrir, la carga perezosa de la paleta reintenta y
// avisa (la cache compartida nunca guarda fallos).
const warmSearchData = () => {
    warmPopularStocks(fetchPopularStocks);
};

// Intencion de apertura (puntero o foco): chunk + datos a la vez.
const preloadSearch = () => {
    preloadDialog();
    warmSearchData();
};

export default function SearchCommand({ renderAs = 'button', label, initialStocks, onNavigate }: SearchCommandProps) {
    const t = useT();
    const resolvedLabel = label ?? t('ui.search.addStock');
    // Guard de hidratación sin efecto: false en SSR y en el primer render
    // del cliente, true tras hidratar (useSyncExternalStore).
    const mounted = useSyncExternalStore(
        () => () => {},
        () => true,
        () => false,
    );
    const triggerRef = useRef<HTMLButtonElement | null>(null);
    const returnFocusRef = useRef<HTMLElement | null>(null);

    // Owner único (lib/search/search-command-store): el estado open/ownerId
    // es compartido; solo la instancia dueña monta el CommandDialog, así que
    // Ctrl+K ya no abre varios diálogos apilados (desktop + icono + drawer).
    const instanceId = useId();
    const { open: storeOpen, ownerId } = useSyncExternalStore(
        subscribeSearchCommand,
        getSearchCommandSnapshot,
        getSearchCommandSnapshot,
    );
    const isDialogOpen = storeOpen && ownerId === instanceId;

    useEffect(() => {
        ensureSearchCommandShortcutListener();
        // Toque pre-hidratación retenido por el script inline (la lupa
        // móvil antes de que React monte, red lenta): esta instancia abre
        // la paleta como pedía el usuario. data-hydrated aparta a la
        // captura desde ya; sin él interceptaría también los clics
        // hidratados y abriría dos veces. La apertura va en microtask
        // (patrón MobileNav): en el doble efecto de StrictMode la primera
        // limpieza desregistra a la dueña y cerraría el store recién
        // abierto; la microtask corre tras el remontaje, ya registrada.
        triggerRef.current?.setAttribute('data-hydrated', '1');
        let alive = true;
        if (consumeEarlySearchOpen(renderAs)) {
            queueMicrotask(() => {
                if (!alive) return;
                preloadSearch();
                openSearchCommand(instanceId);
            });
        }
        const unregister = registerSearchCommandInstance({
            id: instanceId,
            isTriggerVisible: () => {
                const el = triggerRef.current;
                return !!el && el.getClientRects().length > 0;
            },
            captureReturnFocus: () => {
                returnFocusRef.current = document.activeElement instanceof HTMLElement && document.activeElement !== document.body
                    ? document.activeElement : triggerRef.current;
            },
        });
        return () => {
            alive = false;
            unregister();
        };
    }, [instanceId, renderAs]);

    // Calentado en segundo plano: cuando el navegador queda libre tras
    // montar el shell, las populares quedan listas antes del primer Ctrl+K.
    // El loader deduplica entre instancias (desktop, icono movil, drawer).
    useEffect(() => {
        if (!('requestIdleCallback' in window)) {
            // setTimeout global (no window.): tras el narrowing 'in window' el tipo
            // de window es never.
            const id = setTimeout(warmSearchData, 4000);
            return () => clearTimeout(id);
        }
        const id = window.requestIdleCallback(warmSearchData, { timeout: 8000 });
        return () => window.cancelIdleCallback(id);
    }, []);

    const openSearch = () => {
        preloadSearch();
        openSearchCommand(instanceId);
    };

    const getFocusTarget = () =>
        returnFocusRef.current?.isConnected ? returnFocusRef.current : triggerRef.current;

    // La misma geometría antes y después de hidratar: el acceso no salta
    // al registrarse el owner ni al abrir la paleta.
    const trigger = {
        ref: triggerRef,
        type: 'button',
        tabIndex: mounted ? undefined : -1,
        'aria-hidden': mounted ? undefined : true,
        'aria-haspopup': 'dialog',
        'data-early-open': 'search',
        'data-early-open-detail': renderAs,
        'aria-expanded': isDialogOpen,
        'data-testid': mounted ? 'search-command-trigger' : undefined,
        onClick: mounted ? openSearch : undefined,
    } as const;

    return (
        <>
            {renderAs === 'text' ? (
                <button {...trigger} onPointerDown={preloadSearch} className="search-text">{resolvedLabel}</button>
            ) : renderAs === 'icon' ? (
                <button
                    {...trigger}
                    onPointerDown={preloadSearch}
                    aria-label={t('ui.search.openAria')}
                    className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-xl border border-chrome-search-border bg-surface-2 text-accent-ink transition-colors hover:border-nav-active"
                >
                    <Search aria-hidden="true" className="h-5 w-5" />
                </button>
            ) : (
                <button
                    {...trigger}
                    onPointerDown={preloadSearch}
                    aria-keyshortcuts="Control+k Meta+k"
                    onFocus={preloadSearch}
                    className="flex h-11 w-full min-w-0 items-center gap-2.5 rounded-xl border border-chrome-search-border bg-surface-2 px-3 text-sm text-chrome-ink transition-colors hover:border-nav-active hover:text-ink-heading"
                >
                    <Search aria-hidden="true" className="h-4 w-4 shrink-0 text-accent-ink" />
                    <span className="min-w-0 flex-1 truncate text-left">{t('ui.search.stocksPlaceholder')}</span>
                    <kbd className="hidden shrink-0 rounded-md border border-chrome-search-border bg-surface-0 px-1.5 py-0.5 font-mono text-xs text-foreground sm:inline-flex">
                        Ctrl+K
                    </kbd>
                </button>
            )}
            {/* Owner sticky: tras cerrar, la misma instancia sigue montando el
                diálogo (cerrado) para que Radix complete animación y
                devolución de foco. */}
            {ownerId === instanceId && (
                <SearchCommandDialog open={isDialogOpen} initialStocks={initialStocks} getFocusTarget={getFocusTarget} onNavigate={onNavigate} />
            )}
        </>
    )
}
