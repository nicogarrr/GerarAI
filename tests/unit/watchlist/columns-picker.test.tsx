import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// useSearchParams lee la URL real del documento: una navegación cliente del
// mismo segmento se simula con history.replaceState + rerender.
// `override` simula el desfase de Next real: tras un replaceState local,
// useSearchParams sigue devolviendo el colsParam anterior durante un render.
const params = vi.hoisted(() => ({ override: null as string | null }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(params.override ?? window.location.search) }));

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
    params.override = null;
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


describe('IAW-14 v4: la escritura local no se deshace antes del sync de Next', () => {
    // Brazos del auditor sobre Next 16.5.1 real: el desfase entre replaceState
    // y useSearchParams se reproduce con params.override (colsParam "viejo").
    it('cambio local A→B CON localStorage: marcar PER sobrevive al render con colsParam viejo', () => {
        window.history.replaceState(null, '', '/watchlist?cols=price');
        params.override = 'cols=price'; // Next sirve el colsParam actual; el lag se simula manteniéndolo
        const view = render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).not.toBeChecked();
        fireEvent.click(screen.getByRole('checkbox', { name: 'PER' }));
        // La escritura local ya llevó cols=price,pe a la URL real, pero Next
        // sigue devolviendo el colsParam ANTERIOR (aún no sincroniza).
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).toContain('cols=price%2Cpe');
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,pe');
        view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).toContain('cols=price%2Cpe');
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBe('price,pe');
        params.override = null; // sync: el eco de la escritura local se ignora
        view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).toContain('cols=price%2Cpe');
    });

    it('cambio local A→B SIN localStorage: la cookie conserva la elección y nada se revierte', () => {
        const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('blocked'); });
        const getItem = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('blocked'); });
        try {
            window.history.replaceState(null, '', '/watchlist?cols=price');
            params.override = 'cols=price';
            const view = render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
            expect(screen.getByRole('checkbox', { name: 'PER' })).not.toBeChecked();
            fireEvent.click(screen.getByRole('checkbox', { name: 'PER' }));
            expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
            expect(window.location.search).toContain('cols=price%2Cpe');
            expect(readWatchlistColumnsCookie()).toEqual(['price', 'pe']);
            view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
            expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
            expect(window.location.search).toContain('cols=price%2Cpe');
            params.override = null;
            view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
            expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
            expect(window.location.search).toContain('cols=price%2Cpe');
        } finally {
            setItem.mockRestore();
            getItem.mockRestore();
        }
    });

    it('Restablecer con colsParam viejo NO revive la URL/cookie anteriores, y la recarga queda limpia', () => {
        window.history.replaceState(null, '', '/watchlist?cols=price');
        params.override = 'cols=price';
        const view = render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).not.toBeChecked();
        fireEvent.click(screen.getByRole('button', { name: /Restablecer|Mostrar todas/ }));
        expect(window.location.search).not.toContain('cols=');
        expect(window.localStorage.getItem(WATCHLIST_COLUMNS_STORAGE_KEY)).toBeNull();
        expect(readWatchlistColumnsCookie()).toBeNull();
        // Con deps [colsParam, visible], este render con colsParam viejo
        // re-adoptaba A y revivía URL+cookie.
        view.rerender(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).not.toContain('cols=');
        expect(readWatchlistColumnsCookie()).toBeNull();
        // Recarga en /watchlist sin cols: todo visible, nada que adoptar.
        params.override = null;
        cleanup();
        render(<LocaleProvider locale="es"><WatchlistColumnsPicker /></LocaleProvider>);
        expect(screen.getByRole('checkbox', { name: 'PER' })).toBeChecked();
        expect(window.location.search).not.toContain('cols=');
    });
});
