import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import SavedViewsBar from '@/components/share/SavedViewsBar';
import { SAVED_VIEWS_KEY } from '@/lib/saved-views';

const existing = {
    id: 'watchlist:/watchlist?sort=pe',
    name: 'PER bajo',
    scope: 'watchlist',
    href: '/watchlist?sort=pe',
    createdAt: 1,
};
const bar = () => <SavedViewsBar scope="watchlist" currentHref="/watchlist?sort=price" />;

function nameNewView() {
    fireEvent.click(screen.getByRole('button', { name: 'Guardar vista' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Nombre de la vista' }), { target: { value: 'Por precio' } });
}

beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify([existing]));
});
afterEach(() => vi.restoreAllMocks());

describe('persistencia de vistas guardadas', () => {
    it('si el navegador rechaza la escritura, no afirma que guardó y conserva el nombre para reintentar', () => {
        const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('', 'QuotaExceededError'); });
        render(bar());
        nameNewView();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo guardar la vista en este navegador.');
        expect(screen.getByRole('textbox', { name: 'Nombre de la vista' })).toHaveValue('Por precio');
        expect(screen.queryByRole('link', { name: 'Por precio' })).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'PER bajo' })).toBeInTheDocument();
        write.mockRestore();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        expect(screen.getByRole('status')).toHaveTextContent('Vista guardada en este navegador.');
        expect(screen.getByRole('link', { name: 'Por precio' })).toBeInTheDocument();
        expect(JSON.parse(window.localStorage.getItem(SAVED_VIEWS_KEY)!)).toEqual([
            expect.objectContaining({ name: 'Por precio' }), existing,
        ]);
    });

    it('si no puede borrar la vista, la mantiene visible y comunica el fallo', () => {
        const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('', 'SecurityError'); });
        render(bar());
        fireEvent.click(screen.getByRole('button', { name: 'Borrar la vista PER bajo' }));
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo borrar la vista en este navegador.');
        expect(screen.getByRole('link', { name: 'PER bajo' })).toBeInTheDocument();
        expect(JSON.parse(window.localStorage.getItem(SAVED_VIEWS_KEY)!)).toEqual([existing]);
        write.mockRestore();
        fireEvent.click(screen.getByRole('button', { name: 'Borrar la vista PER bajo' }));
        expect(screen.queryByRole('link', { name: 'PER bajo' })).not.toBeInTheDocument();
        expect(screen.getByRole('status')).toBeEmptyDOMElement();
        expect(JSON.parse(window.localStorage.getItem(SAVED_VIEWS_KEY)!)).toEqual([]);
    });

    it('no sustituye otras vistas si la lectura falla aunque la escritura esté disponible', () => {
        render(bar());
        const read = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('', 'SecurityError'); });
        const write = vi.spyOn(Storage.prototype, 'setItem');
        nameNewView();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        expect(write).not.toHaveBeenCalled();
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo guardar la vista en este navegador.');
        read.mockRestore();
        expect(JSON.parse(window.localStorage.getItem(SAVED_VIEWS_KEY)!)).toEqual([existing]);
    });
});
