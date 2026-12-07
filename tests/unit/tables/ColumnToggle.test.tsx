import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import ColumnToggle from '@/components/tables/ColumnToggle';

const columns = [
    { key: 'name', label: 'Nombre' },
    { key: 'price', label: 'Precio', priority: true },
    { key: 'change', label: 'Cambio', priority: true },
    { key: 'mktcap', label: 'Cap.' },
];

const labels = { button: 'Columnas', reset: 'Restablecer' };

const stubViewport = (mobile: boolean) => {
    vi.stubGlobal('matchMedia', (query: string) => ({
        matches: mobile && query === '(max-width: 767px)',
        addEventListener() {},
        removeEventListener() {},
    }));
};

const wrapper = (container: HTMLElement) =>
    container.querySelector('[data-coltoggle="screener"]') as HTMLElement;

const renderToggle = async () => {
    const r = render(
        <ColumnToggle tableId="screener" columns={columns} labels={labels}>
            <table>
                <tbody>
                    <tr>
                        <td data-col="name">x</td>
                    </tr>
                </tbody>
            </table>
        </ColumnToggle>,
    );
    // La eleccion guardada/default se aplica en microtarea tras montar (ver componente).
    await act(async () => {});
    return r;
};

beforeEach(() => {
    window.localStorage.clear();
    stubViewport(false);
});

describe('ColumnToggle', () => {
    it('renderiza el boton, un checkbox por columna y el boton de restablecer', async () => {
        await renderToggle();
        expect(screen.getByText('Columnas')).toBeInTheDocument();
        for (const c of columns) {
            expect(screen.getByLabelText(c.label)).toBeChecked();
        }
        expect(screen.getByRole('button', { name: 'Restablecer' })).toBeInTheDocument();
    });

    it('los hijos (la tabla) se renderizan dentro del contenedor data-coltoggle', async () => {
        const { container } = await renderToggle();
        expect(wrapper(container).querySelector('td[data-col="name"]')?.textContent).toBe('x');
    });

    it('al desmarcar una columna se anade a data-hidden y persiste en localStorage', async () => {
        const { container } = await renderToggle();
        fireEvent.click(screen.getByLabelText('Cap.'));
        expect(wrapper(container).dataset.hidden).toBe('mktcap');
        expect(JSON.parse(window.localStorage.getItem('cols:screener')!)).toEqual(['mktcap']);
        expect(screen.getByLabelText('Cap.')).not.toBeChecked();
    });

    it('al remarcarla se quita de data-hidden y del storage', async () => {
        const { container } = await renderToggle();
        fireEvent.click(screen.getByLabelText('Cap.'));
        fireEvent.click(screen.getByLabelText('Cap.'));
        expect(wrapper(container).dataset.hidden).toBe('');
        expect(JSON.parse(window.localStorage.getItem('cols:screener')!)).toEqual([]);
    });

    it('acumula varias columnas ocultas en data-hidden', async () => {
        const { container } = await renderToggle();
        fireEvent.click(screen.getByLabelText('Nombre'));
        fireEvent.click(screen.getByLabelText('Precio'));
        expect(wrapper(container).dataset.hidden).toBe('name price');
    });

    it('aplica la eleccion guardada al montar (manda sobre el default)', async () => {
        window.localStorage.setItem('cols:screener', JSON.stringify(['price']));
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('price');
        expect(screen.getByLabelText('Precio')).not.toBeChecked();
    });

    it('ignora un valor guardado corrupto y cae al default', async () => {
        window.localStorage.setItem('cols:screener', '{"roto"');
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('');
    });

    it('ignora un valor guardado que no es array y cae al default', async () => {
        window.localStorage.setItem('cols:screener', JSON.stringify({ no: 'array' }));
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('');
    });

    it('filtra claves guardadas que ya no existen en la tabla', async () => {
        window.localStorage.setItem('cols:screener', JSON.stringify(['name', 'fantasma']));
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('name');
    });

    it('sin eleccion guardada, en movil oculta por defecto las no prioritarias', async () => {
        stubViewport(true);
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('name mktcap');
        expect(screen.getByLabelText('Precio')).toBeChecked();
        expect(screen.getByLabelText('Nombre')).not.toBeChecked();
    });

    it('sin eleccion guardada, en desktop lo muestra todo', async () => {
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('');
    });

    it('la eleccion guardada manda tambien en movil', async () => {
        stubViewport(true);
        window.localStorage.setItem('cols:screener', JSON.stringify([]));
        const { container } = await renderToggle();
        expect(wrapper(container).dataset.hidden).toBe('');
    });

    it('Restablecer borra el storage y vuelve al default del viewport', async () => {
        stubViewport(true);
        const { container } = await renderToggle();
        fireEvent.click(screen.getByLabelText('Precio'));
        expect(window.localStorage.getItem('cols:screener')).not.toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Restablecer' }));
        expect(window.localStorage.getItem('cols:screener')).toBeNull();
        expect(wrapper(container).dataset.hidden).toBe('name mktcap');
    });

    it('Restablecer en desktop deja todo visible', async () => {
        const { container } = await renderToggle();
        fireEvent.click(screen.getByLabelText('Nombre'));
        fireEvent.click(screen.getByRole('button', { name: 'Restablecer' }));
        expect(wrapper(container).dataset.hidden).toBe('');
    });

    it('sin localStorage disponible la eleccion vive solo en memoria y no rompe', async () => {
        const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
            throw new Error('denegado');
        });
        const getItem = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
            throw new Error('denegado');
        });
        const { container } = await renderToggle();
        expect(() => fireEvent.click(screen.getByLabelText('Cap.'))).not.toThrow();
        expect(wrapper(container).dataset.hidden).toBe('mktcap');
        setItem.mockRestore();
        getItem.mockRestore();
    });
});
