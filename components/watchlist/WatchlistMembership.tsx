'use client';

import { useT } from '@/lib/i18n/client';
import { createContext, useContext, useState, type ReactNode } from 'react';

const Membership = createContext({ removed: new Set<string>(), confirmRemoval: (_symbol: string) => {} });
const normalize = (symbol: string) => symbol.trim().toUpperCase();

/** Confirmed DELETEs stay hidden while the server refresh is still in flight. */
export function WatchlistMembership({ children }: { children: ReactNode }) {
    const [removed, setRemoved] = useState<Set<string>>(() => new Set());
    return <Membership.Provider value={{ removed, confirmRemoval: (symbol) => setRemoved((current) => new Set(current).add(normalize(symbol))) }}>{children}</Membership.Provider>;
}

export function useConfirmWatchlistRemoval() {
    return useContext(Membership).confirmRemoval;
}

// Al resolver un Suspense de cotización, React sustituye la fila completa.
// Recuperar solo el enlace o el menú de la MISMA empresa en la misma tabla;
// nunca mover el foco en una baja, al paginar o si el usuario ya lo cambió.
function keepRowFocus(row: HTMLElement | null) {
    if (!row) return;
    return () => {
        const parent = row.parentElement;
        const active = row.ownerDocument.activeElement;
        if (!parent || !active || !row.contains(active)) return;
        const details = active.closest('details');
        const open = details?.open;
        const selector = details
            ? (active.matches('a') ? 'details a' : 'details summary')
            : (active.matches('a') ? 'a' : null);
        if (!selector) return;
        queueMicrotask(() => {
            if (row.isConnected || !parent.isConnected || row.ownerDocument.activeElement !== row.ownerDocument.body) return;
            const next = Array.from(parent.children).find(child => child.getAttribute('data-watch-symbol') === row.dataset.watchSymbol);
            const target = next?.querySelector<HTMLElement>(selector);
            if (!target || target.getAttribute('href') !== active.getAttribute('href')) return;
            const menu = target.closest('details');
            if (menu && open) menu.open = true;
            target.focus({ preventScroll: true });
        });
    };
}

export function WatchlistEntry({ symbol, as: Tag, children, className }: { symbol: string; as: 'article' | 'tr'; children: ReactNode; className?: string }) {
    const { removed } = useContext(Membership);
    return removed.has(normalize(symbol)) ? null : <Tag ref={keepRowFocus} data-watch-symbol={normalize(symbol)} data-slot={Tag === 'tr' ? 'table-row' : undefined} className={className}>{children}</Tag>;
}

export function WatchlistCount({ symbols, page, totalPages }: { symbols: string[]; page: number; totalPages: number }) {
    const { removed } = useContext(Membership);
    const t = useT();
    const count = symbols.filter((symbol) => !removed.has(normalize(symbol))).length;
    return <span aria-live="polite">{count} {t(count === 1 ? 'watchlist.dca.panel.companyOne' : 'watchlist.dca.panel.companyOther')} · <span className="whitespace-nowrap">{t('watchlist.dca.list.page', { page, pages: totalPages })}</span></span>;
}
