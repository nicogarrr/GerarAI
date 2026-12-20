'use client';

/**
 * Selector de columnas de la watchlist. La elección se guarda en este
 * navegador y se refleja en `?cols=` (sin recargar) para que las
 * vistas guardadas y los enlaces la conserven. Ocultar es CSS sobre
 * `data-col`: la tabla sigue siendo la del servidor, sin duplicar
 * filas ni perder el streaming.
 */
import { useSearchParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import {
    WATCHLIST_COLUMNS, WATCHLIST_COLUMNS_STORAGE_KEY, parseWatchlistColumns,
    readWatchlistColumnsCookie, serializeWatchlistColumns, watchlistColumnsCss,
    writeWatchlistColumnsCookie, type WatchlistColumn,
} from '@/lib/watchlist/columns';

const LABEL_KEYS: Record<WatchlistColumn, TranslationKey> = {
    price: 'watchlist.page.sort.price',
    fairValue: 'watchlist.page.sort.fairValue',
    change: 'watchlist.page.sort.change',
    ret1m: 'watchlist.page.sort.ret1m',
    ret1y: 'watchlist.page.sort.ret1y',
    range52w: 'watchlist.page.sort.range52w',
    marketCap: 'watchlist.page.sort.marketCap',
    pe: 'watchlist.page.sort.pe',
    analyst: 'watchlist.page.analystTarget',
    earnings: 'watchlist.page.sort.earnings',
};

export default function WatchlistColumnsPicker() {
    const t = useT();
    const [visible, setVisible] = useState<WatchlistColumn[]>([...WATCHLIST_COLUMNS]);
    const colsParam = useSearchParams().get('cols');

    useEffect(() => {
        const fromUrl = parseWatchlistColumns(new URLSearchParams(window.location.search).get('cols'));
        let stored: WatchlistColumn[] | null = null;
        try {
            stored = parseWatchlistColumns(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY));
        } catch { /* storage no disponible */ }
        const initial = fromUrl ?? stored ?? readWatchlistColumnsCookie();
        if (!initial) return;
        setVisible(initial);
        // Una vista guardada/compartida (?cols=) se adopta como elección
        // propia: así sobrevive a ordenar/paginar (los enlaces no llevan cols
        // a propósito) aunque el storage no esté disponible (IAW-14).
        if (fromUrl) apply(initial);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // v4: navegar a una vista guardada con <Link> del mismo segmento cambia la
    // URL sin remontar: los cols NO NULOS se adoptan también aquí (antes solo
    // al montar, y la vista compartida no se aplicaba). Sin cols en la URL no
    // se resucita nada: ordenar/paginar ya no llevan cols a propósito. Sin
    // bucle: apply escribe la misma URL (replaceState sincronizado por Next) y
    // la guarda de igualdad corta.
    // El disparador es SOLO colsParam (v4): con `visible` como dependencia, la
    // escritura local (replaceState) llega antes que el colsParam sincronizado
    // por Next y el efecto re-adoptaba la URL vieja, deshaciendo la elección
    // del usuario (y Restablecer revivía la URL/cookie anteriores).
    useEffect(() => {
        const fromUrl = parseWatchlistColumns(colsParam);
        if (!fromUrl) return;
        if (serializeWatchlistColumns(fromUrl) === serializeWatchlistColumns(visible)) return;
        apply(fromUrl);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [colsParam]);

    const apply = (next: WatchlistColumn[]) => {
        setVisible(next);
        const full = next.length === WATCHLIST_COLUMNS.length;
        try {
            if (full) window.localStorage.removeItem(WATCHLIST_COLUMNS_STORAGE_KEY);
            else window.localStorage.setItem(WATCHLIST_COLUMNS_STORAGE_KEY, serializeWatchlistColumns(next));
        } catch { /* storage no disponible: la cookie y la URL conservan la elección */ }
        writeWatchlistColumnsCookie(full ? null : next);
        const url = new URL(window.location.href);
        if (full) url.searchParams.delete('cols');
        else url.searchParams.set('cols', serializeWatchlistColumns(next));
        window.history.replaceState(null, '', url);
    };

    const toggle = (column: WatchlistColumn) => {
        const next = visible.includes(column)
            ? visible.filter((row) => row !== column)
            : [...visible, column];
        if (next.length === 0) return; // nunca una tabla sin métricas
        apply(next);
    };

    return (
        {/* Móvil: details estático y desplegable a ancho de la fila
            (el nav de la página es el relativo); anclado al resumen,
            min-w-56 en rem con letra grande salía por la izquierda
            a 360 px según dónde cayera el resumen en la fila. */}
        <details className="relative max-sm:static" data-testid="watchlist-columns-picker">
            <style>{watchlistColumnsCss(visible)}</style>
            <summary className="flex min-h-11 cursor-pointer list-none items-center rounded px-2 py-2 text-sm font-medium text-gray-200 hover:text-gray-100">
                {t('watchlist.page.columns.title')}
            </summary>
            <div className="surface-elevated absolute right-0 z-10 mt-1 min-w-56 max-w-[calc(100vw-2rem)] rounded-xl border border-gray-700/70 bg-surface-1/95 p-2 shadow-xl backdrop-blur-xl max-sm:inset-x-0 max-sm:min-w-0 max-sm:max-w-none">
                <p className="px-2 pb-2 text-xs text-gray-400">{t('watchlist.page.columns.hint')}</p>
                {WATCHLIST_COLUMNS.map((column) => (
                    <label key={column} className="flex min-h-11 cursor-pointer items-center gap-3 rounded px-2 text-sm text-gray-200 hover:bg-gray-800/60">
                        <input
                            type="checkbox"
                            className="size-5 accent-teal-400"
                            checked={visible.includes(column)}
                            onChange={() => toggle(column)}
                        />
                        {t(LABEL_KEYS[column])}
                    </label>
                ))}
                {visible.length < WATCHLIST_COLUMNS.length ? (
                    <button type="button" onClick={() => apply([...WATCHLIST_COLUMNS])} className="mt-1 flex min-h-11 w-full items-center rounded px-2 text-sm text-teal-300 hover:bg-gray-800/60">
                        {t('watchlist.page.columns.reset')}
                    </button>
                ) : null}
            </div>
        </details>
    );
}
