import { cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import WatchlistColumnsNavGuard from '@/components/watchlist/WatchlistColumnsNavGuard';
import { WATCHLIST_COLUMNS_STORAGE_KEY } from '@/lib/watchlist/columns';

/** IAW-14: la elección de columnas hecha en cliente (replaceState del picker)
 * sobrevive a ordenar/paginar aunque localStorage no esté disponible: el
 * guarda la inyecta en el destino justo antes de navegar. */

function anchor(href: string): HTMLAnchorElement {
    const a = document.createElement('a');
    a.setAttribute('href', href);
    a.textContent = 'ir';
    document.body.appendChild(a);
    return a;
}

beforeEach(() => {
    window.history.replaceState(null, '', '/watchlist');
    window.localStorage.clear();
});

afterEach(() => {
    cleanup();
    document.querySelectorAll('a').forEach((a) => a.remove());
    window.history.replaceState(null, '', '/watchlist');
    window.localStorage.clear();
});

describe('WatchlistColumnsNavGuard', () => {
    it('inyecta los cols de la URL actual en un destino de ordenación sin cols', () => {
        render(<WatchlistColumnsNavGuard />);
        window.history.replaceState(null, '', '/watchlist?cols=price%2Cpe');
        const a = anchor('/watchlist?sort=pe&dir=asc');
        fireEvent.click(a);
        expect(a.getAttribute('href')).toBe('/watchlist?sort=pe&dir=asc&cols=price%2Cpe');
    });

    it('sin cols en la URL actual, usa la elección guardada en localStorage', () => {
        render(<WatchlistColumnsNavGuard />);
        window.localStorage.setItem(WATCHLIST_COLUMNS_STORAGE_KEY, 'pe,price');
        const a = anchor('/watchlist?page=2');
        fireEvent.click(a);
        expect(a.getAttribute('href')).toBe('/watchlist?page=2&cols=price%2Cpe');
    });

    it('sobrevive aunque localStorage lance (modo privado): basta la URL actual', () => {
        render(<WatchlistColumnsNavGuard />);
        window.history.replaceState(null, '', '/watchlist?cols=price');
        const a = anchor('/watchlist?sort=pe&dir=desc');
        fireEvent.click(a);
        expect(a.getAttribute('href')).toBe('/watchlist?sort=pe&dir=desc&cols=price');
    });

    it('no toca destinos con cols, fuera de /watchlist, sin sort/página ni navegación modificada', () => {
        render(<WatchlistColumnsNavGuard />);
        window.history.replaceState(null, '', '/watchlist?cols=price%2Cpe');
        const withCols = anchor('/watchlist?sort=pe&cols=pe');
        const external = anchor('/portfolio?sort=pe');
        const plain = anchor('/watchlist');
        const modified = anchor('/watchlist?sort=pe');
        fireEvent.click(withCols);
        fireEvent.click(external);
        fireEvent.click(plain);
        fireEvent.click(modified, { metaKey: true });
        expect(withCols.getAttribute('href')).toBe('/watchlist?sort=pe&cols=pe');
        expect(external.getAttribute('href')).toBe('/portfolio?sort=pe');
        expect(plain.getAttribute('href')).toBe('/watchlist');
        expect(modified.getAttribute('href')).toBe('/watchlist?sort=pe');
    });

    it('sin elección vigente, el destino queda como estaba', () => {
        render(<WatchlistColumnsNavGuard />);
        const a = anchor('/watchlist?sort=pe&dir=asc');
        fireEvent.click(a);
        expect(a.getAttribute('href')).toBe('/watchlist?sort=pe&dir=asc');
    });
});
