import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// useSearchParams lee la URL real del documento: una navegación cliente del
// mismo segmento se simula con history.replaceState + rerender.
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));

import { LocaleProvider } from '@/lib/i18n/client';
import WatchlistColumnsPicker from '@/components/watchlist/WatchlistColumnsPicker';
import {
    WATCHLIST_COLUMNS, WATCHLIST_COLUMNS_COOKIE, WATCHLIST_COLUMNS_STORAGE_KEY,
    readWatchlistColumnsCookie, writeWatchlistColumnsCookie,
} from '@/lib/watchlist/columns';

function clearCookie() {
    document.cookie = `${WATCHLIST_COLUMNS_COOKIE}=; path=/; max-age=0`;
}

beforeEach(() => {
    window.history.replaceState(null, '', '/watchlist');
    window.localStorage.clear();
    clearCookie();
});

afterEach(() => {
    cleanup();
    window.history.replaceState(null, '', '/watchlist');
    window.localStorage.clear();
    clearCookie();
});

describe('IAW-14: la elección de columnas sobrevive a ordenar/paginar', () => {
    it('los helpers de cookie escriben, leen y borran', () => {
        writeWatchlistColumnsCookie(['price', 'pe']);
        expect(readWatchlistColumnsCookie()).toEqual(['price', 'pe']);
        writeWatchlistColumnsCookie(null);
        expect(readWatchlistColumnsCookie()).toBeNull();
    });

    it('cambiar columnas escribe storage y cookie; restablecer los borra', () => {
        window.localStorage.setItem(WATCHLIST_COLUMNS_STORAGE_KEY, 'pe');
        render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        // Estado inicial desde storage: pe marcada, price no.
        const price = screen.getByRole('checkbox', { name: /Precio/ });
        expect(price).not.toBeChecked();
        // Elegir B (price+pe): ambos canales de continuidad se actualizan.
        fireEvent.click(price);
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,pe');
        expect(readWatchlistColumnsCookie()).toEqual(['price', 'pe']);
        // Restablecer: se borran storage y cookie y la URL pierde cols.
        fireEvent.click(screen.getByRole('button', { name: /Restablecer|Mostrar todas/ }));
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBeNull();
        expect(readWatchlistColumnsCookie()).toBeNull();
        expect(window.location.search).not.toContain('cols=');
    });

    it('una vista compartida (?cols=) se adopta en storage y cookie al abrir', () => {
        window.history.replaceState(null, '', '/watchlist?cols=price%2Cearnings');
        render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,earnings');
        expect(readWatchlistColumnsCookie()).toEqual(['price', 'earnings']);
        expect(screen.getByRole('checkbox', { name: /Precio/ })).toBeChecked();
    });

    it('sin storage disponible, la cookie rehidrata la elección tras navegar', () => {
        writeWatchlistColumnsCookie(['price', 'pe']);
        render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: /Precio/ })).toBeChecked();
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(screen.getByRole('checkbox', { name: '1M' })).not.toBeChecked();
        expect(WATCHLIST_COLUMNS.length).toBeGreaterThan(2);
    });
});


describe('IAW-14 v3: vistas guardadas en navegación del mismo segmento', () => {
    it('un cambio de ?cols= no nulo por navegación cliente se adopta (fixture del auditor)', () => {
        // Montada con todo visible (tras restablecer), un Link de SavedViewsBar
        // navega a la vista guardada dentro del mismo segmento: sin remontar.
        const view = render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        window.history.replaceState(null, '', '/watchlist?cols=price%2Cearnings');
        view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).not.toBeChecked();
        expect(screen.getByRole('checkbox', { name: 'Próx. resultados' })).toBeChecked();
        // Adoptada: storage y cookie la conservan.
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,earnings');
        expect(readWatchlistColumnsCookie()).toEqual(['price', 'earnings']);
    });

    it('navegar a ordenar/paginar (sin cols) NO resucita ni toca la elección', () => {
        window.localStorage.setItem(WATCHLIST_COLUMNS_STORAGE_KEY, 'price,pe');
        const view = render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        window.history.replaceState(null, '', '/watchlist?sort=pe&dir=asc');
        view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).not.toContain('cols=');
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,pe');
    });
});
