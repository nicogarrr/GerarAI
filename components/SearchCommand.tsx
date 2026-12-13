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
        return registerSearchCommandInstance({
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
    }, [instanceId]);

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

    // Evitar hydration mismatch: el fallback pre-hidratado debe ser
    // visualmente IDENTICO al boton hidratado (input sutil), no una pildora
    // primaria con el label crudo. Sin onClick hasta montar.
    if (!mounted) {
        if (renderAs === 'icon') {
            return (
                <button type="button" tabIndex={-1} aria-hidden="true"
                    className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-gray-300">
                    <Search aria-hidden="true" className="h-5 w-5" />
                </button>
            );
        }
        if (renderAs === 'text') {
            return <button type="button" tabIndex={-1} aria-hidden="true" className="search-text">{resolvedLabel}</button>;
        }
        return (
            <button
                type="button"
                tabIndex={-1}
                aria-hidden="true"
                className="flex h-9 max-sm:min-h-11 w-full items-center gap-2.5 rounded-lg border border-gray-700/70 bg-surface-1/90 px-3.5 text-sm text-gray-400 shadow-xs backdrop-blur-sm"
            >
                <Search aria-hidden="true" className="h-4 w-4 shrink-0 text-gray-500" />
                {/* truncate: con un nombre de usuario largo (md+) la caja se
                    estrecha; sin él el placeholder envolvía a dos líneas y el
                    kbd se montaba sobre el texto (medido a 768px). */}
                <span className="min-w-0 flex-1 truncate text-left">{t('ui.search.stocksPlaceholder')}</span>
                <kbd className="hidden shrink-0 items-center gap-1 rounded border border-gray-700/80 bg-surface-0/80 px-1.5 py-0.5 font-mono text-xs text-gray-500 sm:inline-flex">
                    Ctrl+K
                </kbd>
            </button>
        );
    }

    return (
        <>
            {renderAs === 'text' ? (
                <button
                    type="button"
                    ref={triggerRef}
                    onClick={openSearch}
                    onPointerDown={preloadSearch}
                    className="search-text"
                    data-testid="search-command-trigger"
                >
                    {resolvedLabel}
                </button>
            ) : renderAs === 'icon' ? (
                <button
                    type="button"
                    ref={triggerRef}
                    onClick={openSearch}
                    onPointerDown={preloadSearch}
                    aria-label={t('ui.search.openAria')}
                    data-testid="search-command-trigger"
                    className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg p-2 text-gray-300 transition-colors hover:bg-gray-700/50 hover:text-white"
                >
                    <Search aria-hidden="true" className="h-5 w-5" />
                </button>
            ) : (
                <button
                    type="button"
                    ref={triggerRef}
                    onClick={openSearch}
                    onPointerDown={preloadSearch}
                    onFocus={preloadSearch}
                    className="flex h-9 max-sm:min-h-11 w-full items-center gap-2.5 rounded-lg border border-gray-700/70 bg-surface-1/90 px-3.5 text-sm text-gray-400 shadow-xs backdrop-blur-sm transition-all duration-150 hover:border-gray-600 hover:bg-surface-2/90 hover:text-gray-200"
                    data-testid="search-command-trigger"
                >
                    <Search aria-hidden="true" className="h-4 w-4 shrink-0 text-gray-500" />
                    <span className="min-w-0 flex-1 truncate text-left">{t('ui.search.stocksPlaceholder')}</span>
                    <kbd className="hidden shrink-0 items-center gap-1 rounded border border-gray-700/80 bg-surface-0/80 px-1.5 py-0.5 font-mono text-xs text-gray-500 sm:inline-flex">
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
