"use client"

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Scale, X } from "lucide-react";
import { useT } from "@/lib/i18n/client";
import {
    clearCompareStocks,
    loadCompareStocks,
    removeCompareStock,
    subscribeSavedStocks,
    type SavedStock,
} from "@/lib/search/saved-stocks";
import { startSavedStocksSync } from "@/lib/search/saved-stocks-sync";
import { startViewPrefsSync } from "@/lib/ui/view-prefs-sync";

/**
 * Bandeja persistente del comparador: vive en el shell autenticado, así
 * que las empresas añadidas desde el buscador (Ctrl+K) siguen ahí al
 * navegar, recargar o volver otro día (localStorage, ver saved-stocks).
 * Solo aparece si hay algo en la bandeja y nunca sobre el propio
 * comparador, donde la selección ya se edita en la tabla.
 */
export default function CompareTray({
    initialSavedStocks,
    initialViewPrefs,
}: {
    initialSavedStocks?: string | null;
    initialViewPrefs?: string | null;
} = {}) {
    const t = useT();
    const compareHintId = useId();
    const pathname = usePathname();
    const [stocks, setStocks] = useState<SavedStock[]>([]);
    const trayRef = useRef<HTMLDivElement>(null);
    const visible = stocks.length > 0 && pathname !== '/comparador';

    useLayoutEffect(() => {
        const tray = trayRef.current;
        if (!visible || !tray) return;
        const rootStyle = document.documentElement.style;
        const syncHeight = () => {
            rootStyle.setProperty('--compare-tray-h', `${Math.ceil(tray.getBoundingClientRect().height)}px`);
        };
        syncHeight();
        // Las pastillas pueden pasar a otra fila con el ancho o la letra.
        const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(syncHeight);
        observer?.observe(tray, { box: 'border-box' });
        if (!observer) window.addEventListener('resize', syncHeight);
        return () => {
            observer?.disconnect();
            if (!observer) window.removeEventListener('resize', syncHeight);
            rootStyle.removeProperty('--compare-tray-h');
        };
    }, [visible, stocks.length]);

    useEffect(() => {
        const sync = () => setStocks(loadCompareStocks());
        sync();
        const unsubscribe = subscribeSavedStocks(sync);
        // Favoritos/recientes/comparador siguen a la cuenta (P2.5).
        const stopSync = startSavedStocksSync(initialSavedStocks);
        // Columnas/filtros por vista también (P2.6).
        const stopViewPrefsSync = startViewPrefsSync(initialViewPrefs);
        return () => {
            unsubscribe();
            stopSync();
            stopViewPrefsSync();
        };
    }, [initialSavedStocks, initialViewPrefs]);

    if (!visible) return null;

    const symbols = stocks.map((stock) => stock.symbol).join(", ");
    return (
        <div
            ref={trayRef}
            data-compare-tray
            role="region"
            aria-label={t("ui.compare.trayLabel", { symbols })}
            className="fixed inset-x-3 bottom-[calc(var(--bottom-nav-h)+0.75rem+env(safe-area-inset-bottom))] z-40 mx-auto flex max-w-2xl flex-wrap items-center gap-2 rounded-2xl border border-teal-800 bg-surface-1/95 px-3 py-2 shadow-lg backdrop-blur md:bottom-[calc(1.5rem+env(safe-area-inset-bottom))]"
        >
            <Scale aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-300" />
            <ul className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                {stocks.map((stock) => (
                    <li
                        key={stock.symbol}
                        className="inline-flex items-center gap-1 rounded-full border border-gray-700 bg-surface-2 py-0.5 pl-2.5 pr-1 text-sm text-gray-100"
                    >
                        <span className="font-mono font-semibold">{stock.symbol}</span>
                        <button
                            type="button"
                            aria-label={t("ui.compare.remove", { symbol: stock.symbol })}
                            onClick={() => setStocks(removeCompareStock(stock.symbol))}
                            className="inline-flex h-11 w-11 items-center justify-center rounded-full text-gray-400 transition-colors hover:bg-surface-0 hover:text-gray-100"
                        >
                            <X aria-hidden="true" className="h-3.5 w-3.5" />
                        </button>
                    </li>
                ))}
            </ul>
            {stocks.length < 2 ? (
                <span id={compareHintId} className="min-w-0 basis-full text-sm text-gray-400 md:basis-auto">{t("ui.compare.trayHint")}</span>
            ) : null}
            <button
                type="button"
                onClick={() => setStocks(clearCompareStocks())}
                className="inline-flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400 transition-colors hover:text-gray-100"
            >
                {t("ui.compare.clear")}
            </button>
            {stocks.length < 2 ? (
                <button
                    type="button"
                    disabled
                    aria-describedby={compareHintId}
                    className="inline-flex min-h-11 items-center rounded-lg bg-surface-2 px-3 text-sm font-semibold text-gray-500"
                >
                    {t("ui.compare.trayOpen", { n: stocks.length })}
                </button>
            ) : (
                <Link
                    href={`/comparador?symbols=${encodeURIComponent(stocks.map((s) => s.symbol).join(","))}`}
                    className="inline-flex min-h-11 items-center rounded-lg bg-teal-500 px-3 text-sm font-semibold text-gray-950 transition-colors hover:bg-teal-400"
                >
                    {t("ui.compare.trayOpen", { n: stocks.length })}
                </Link>
            )}
        </div>
    );
}
