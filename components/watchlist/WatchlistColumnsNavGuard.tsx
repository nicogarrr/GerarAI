'use client';

import { useEffect } from 'react';

import {
    parseWatchlistColumns,
    serializeWatchlistColumns,
    WATCHLIST_COLUMNS_STORAGE_KEY,
} from '@/lib/watchlist/columns';

/**
 * IAW-14: los enlaces de ordenar/paginar se renderizan en servidor con los
 * `cols` que tenía la URL al cargar. Una elección de columnas hecha después
 * en cliente solo vive en la URL (replaceState del picker) y en
 * localStorage; al navegar por un enlace viejo, la URL perdía la elección.
 * Este guarda la inyecta en el destino justo antes de navegar (fase de
 * captura, sin impedir la navegación): la elección sobrevive incluso con
 * localStorage no disponible. Sin elección, el destino queda como estaba.
 */
export default function WatchlistColumnsNavGuard() {
    useEffect(() => {
        const onClick = (event: MouseEvent) => {
            if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            const anchor = (event.target as Element | null)?.closest?.('a[href]');
            if (!anchor) return;
            const href = anchor.getAttribute('href') || '';
            if (!href.startsWith('/watchlist')) return;
            const url = new URL(href, window.location.origin);
            if (url.pathname !== '/watchlist' || url.searchParams.has('cols')) return;
            if (!url.searchParams.has('sort') && !url.searchParams.has('dir') && !url.searchParams.has('page')) return;
            let stored: ReturnType<typeof parseWatchlistColumns> = null;
            try {
                stored = parseWatchlistColumns(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY));
            } catch { /* storage no disponible: solo cuenta la URL actual */ }
            const current = parseWatchlistColumns(new URLSearchParams(window.location.search).get('cols')) ?? stored;
            if (!current) return;
            url.searchParams.set('cols', serializeWatchlistColumns(current));
            anchor.setAttribute('href', `${url.pathname}${url.search}${url.hash}`);
        };
        document.addEventListener('click', onClick, true);
        return () => document.removeEventListener('click', onClick, true);
    }, []);
    return null;
}
