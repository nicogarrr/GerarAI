import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import OpenStockTabs from '@/components/workspace/OpenStockTabs';

const route = vi.hoisted(() => ({ pathname: '/portfolio', ticker: undefined as string | undefined }));
vi.mock('next/navigation', () => ({
    usePathname: () => route.pathname,
    useParams: () => route.ticker ? { ticker: route.ticker } : {},
}));

const keys = (id: string) => `gerarai:pestanas:${id}:v1`;
const workspace = () => within(screen.getByRole('navigation', { name: 'Acciones abiertas' }));
const newList = () => workspace().getByRole('button', { name: 'Nueva lista' });
const name = () => workspace().getByRole('textbox', { name: 'Nombre de la lista' });
const symbols = () => workspace().getByRole('textbox', { name: 'Símbolos separados por comas' });

beforeEach(() => {
    route.pathname = '/portfolio';
    route.ticker = undefined;
});

describe('Pestañas de acciones y listas con nombre', () => {
    it('mantiene la ayuda y Nueva lista disponibles sin el párrafo repetido sobre cada página', () => {
        render(<OpenStockTabs userId="demo" />);
        expect(workspace().queryByText(/Abre una ficha o crea una lista/)).not.toBeInTheDocument();
        expect(workspace().getByRole('button', { name: /Pestañas y listas/ })).toBeVisible();
        expect(newList()).toHaveAttribute('aria-expanded', 'false');
        fireEvent.click(newList());
        expect(newList()).toHaveAttribute('aria-expanded', 'true');
        expect(name()).toHaveFocus();
        fireEvent.change(name(), { target: { value: 'Rentas' } });
        fireEvent.keyDown(name(), { key: 'Escape' });
        expect(newList()).toHaveFocus();
        expect(workspace().queryByRole('textbox')).not.toBeInTheDocument();
        fireEvent.click(newList());
        expect(name()).toHaveValue('Rentas');
    });

    it.each(['news', 'sources', 'assistant', 'moat-ranking'])('no inventa un ticker al visitar /research/%s', (suffix) => {
        route.pathname = '/research/' + suffix;
        render(<OpenStockTabs userId="demo" />);
        expect(workspace().queryByRole('link')).toBeNull();
        expect(window.localStorage.getItem(keys('demo'))).toBe('[]');
    });

    it('respeta la ficha real aunque su símbolo coincida con una ruta y enfoca la vecina al cerrarla', () => {
        route.pathname = '/research/NEWS';
        route.ticker = 'NEWS';
        const { rerender } = render(<OpenStockTabs userId="demo" />);
        expect(workspace().getByRole('link', { name: 'NEWS' })).toHaveAttribute('aria-current', 'page');
        route.pathname = '/research/itx.mc';
        route.ticker = 'itx.mc';
        rerender(<OpenStockTabs userId="demo" />);
        const current = workspace().getByRole('link', { name: 'ITX.MC' });
        expect(current).toHaveAttribute('aria-current', 'page');
        expect(current).toHaveAttribute('href', '/research/ITX.MC');
        expect(workspace().getByRole('link', { name: 'NEWS' })).not.toHaveAttribute('aria-current');
        fireEvent.click(workspace().getByRole('button', { name: 'Cerrar la pestaña NEWS' }));
        expect(current).toHaveFocus();
        fireEvent.click(workspace().getByRole('button', { name: 'Cerrar la pestaña ITX.MC' }));
        expect(newList()).toHaveFocus();
    });

    it('crea y despliega la lista, conserva el foco, valida y persiste solo sus símbolos normalizados', () => {
        const { unmount } = render(<OpenStockTabs userId="demo" />);
        fireEvent.click(newList());
        fireEvent.change(name(), { target: { value: 'Dividendos' } });
        fireEvent.click(workspace().getByRole('button', { name: 'Crear lista' }));
        expect(workspace().getByRole('alert')).toHaveTextContent('Revisa el nombre');
        fireEvent.change(symbols(), { target: { value: 'amd, MSFT, AMD' } });
        fireEvent.click(workspace().getByRole('button', { name: 'Crear lista' }));
        const list = workspace().getByRole('button', { name: /Dividendos.*2 símbolos/ });
        expect(list).toHaveFocus();
        expect(list).toHaveAttribute('aria-expanded', 'true');
        expect(workspace().getByRole('link', { name: 'AMD' })).toHaveAttribute('href', '/research/AMD');
        fireEvent.click(workspace().getByRole('button', { name: /Cerrar la pestaña AMD/ }));
        expect(workspace().getByRole('link', { name: 'MSFT' })).toHaveFocus();
        unmount();
        render(<OpenStockTabs userId="demo" />);
        fireEvent.click(workspace().getByRole('button', { name: /Dividendos.*1 Ticker/ }));
        expect(workspace().getByRole('link', { name: 'MSFT' })).toHaveAttribute('href', '/research/MSFT');
        expect(workspace().queryByRole('link', { name: 'AMD' })).toBeNull();
        fireEvent.click(workspace().getByRole('button', { name: 'Eliminar la lista Dividendos' }));
        expect(newList()).toHaveFocus();
        expect(window.localStorage.getItem(keys('demo'))).toBe('[]');
    });

    it('añade la ficha actual una sola vez y permite volver desde el último símbolo sin perder el foco', () => {
        route.pathname = '/research/AMD';
        route.ticker = 'AMD';
        localStorage.setItem(keys('demo'), JSON.stringify([{ tipo: 'lista', id: 'list-1', titulo: 'Chips', tickers: ['TXN'] }]));
        render(<OpenStockTabs userId="demo" />);
        const list = workspace().getByRole('button', { name: /^Chips/ });
        fireEvent.click(list);
        const group = within(workspace().getByRole('group', { name: 'Chips' }));
        fireEvent.click(group.getByRole('button', { name: 'Añadir AMD a esta lista' }));
        expect(group.getByRole('link', { name: 'AMD' })).toHaveAttribute('href', '/research/AMD');
        expect(group.queryByRole('button', { name: /Añadir/ })).toBeNull();
        fireEvent.click(group.getByRole('button', { name: /Cerrar la pestaña TXN/ }));
        fireEvent.click(group.getByRole('button', { name: /Cerrar la pestaña AMD/ }));
        expect(list).toHaveFocus();
        expect(workspace().getByRole('link', { name: 'AMD' })).toHaveAttribute('aria-current', 'page');
    });

    it('no traslada ni la lista guardada ni el borrador al cambiar de cuenta', () => {
        localStorage.setItem(keys('one'), JSON.stringify([{ tipo: 'lista', id: 'list-1', titulo: 'Uno', tickers: ['AAA'] }]));
        const { rerender } = render(<OpenStockTabs userId="one" />);
        fireEvent.click(newList());
        fireEvent.change(name(), { target: { value: 'Borrador' } });
        rerender(<OpenStockTabs userId="two" />);
        expect(workspace().queryByText('Uno')).toBeNull();
        expect(workspace().queryByRole('textbox')).toBeNull();
        fireEvent.click(newList());
        expect(name()).toHaveValue('');
        expect(localStorage.getItem(keys('two'))).toBe('[]');
        expect(localStorage.getItem(keys('one'))).toContain('AAA');
    });

    it('cuenta los símbolos distintos y no guarda una lista recortada ni pierde el borrador', () => {
        render(<OpenStockTabs userId="demo" />);
        fireEvent.click(newList());
        const values = Array.from({ length: 50 }, (_, i) => 'SYM' + i);
        const over = [...values, 'MSFT'].join(', ');
        fireEvent.change(name(), { target: { value: 'Rentas' } });
        fireEvent.change(symbols(), { target: { value: over } });
        const create = workspace().getByRole('button', { name: 'Crear lista' });
        expect(symbols()).toHaveAccessibleDescription(/51 de 50 símbolos distintos/);
        expect(symbols()).toHaveAttribute('aria-invalid', 'true');
        expect(create).toBeDisabled();
        fireEvent.submit(workspace().getByRole('form'));
        expect(localStorage.getItem(keys('demo'))).toBe('[]');
        fireEvent.keyDown(symbols(), { key: 'Escape' });
        fireEvent.click(newList());
        expect(name()).toHaveValue('Rentas');
        expect(symbols()).toHaveValue(over);
        fireEvent.change(symbols(), { target: { value: [...values, ' sym0  ', 'SYM1'].join(',') } });
        expect(symbols()).toHaveAccessibleDescription(/50 de 50 símbolos distintos/);
        expect(symbols()).not.toHaveAttribute('aria-invalid', 'true');
        fireEvent.click(workspace().getByRole('button', { name: 'Crear lista' }));
        expect(JSON.parse(localStorage.getItem(keys('demo'))!)).toEqual([
            expect.objectContaining({ titulo: 'Rentas', tickers: values }),
        ]);
    });

    it('al alcanzar las 12 pestañas permite cerrar una y completar la lista sin repetir los campos', () => {
        const tabs = Array.from({ length: 12 }, (_, i) => ({
            id: 'tab-' + i, tipo: 'accion', titulo: 'SYM' + i, tickers: ['SYM' + i],
        }));
        localStorage.setItem(keys('demo'), JSON.stringify(tabs));
        render(<OpenStockTabs userId="demo" />);
        fireEvent.click(newList());
        fireEvent.change(name(), { target: { value: 'Rentas' } });
        fireEvent.change(symbols(), { target: { value: 'MSFT' } });
        expect(name()).toHaveAccessibleDescription(/12 de 12 pestañas abiertas/);
        const create = workspace().getByRole('button', { name: 'Crear lista' });
        expect(create).toBeDisabled();
        fireEvent.submit(workspace().getByRole('form'));
        expect(localStorage.getItem(keys('demo'))).toBe(JSON.stringify(tabs));
        fireEvent.click(workspace().getByRole('button', { name: 'Cerrar la pestaña SYM0' }));
        expect(name()).toHaveValue('Rentas');
        expect(symbols()).toHaveValue('MSFT');
        expect(create).toBeEnabled();
        fireEvent.click(create);
        expect(workspace().getByRole('button', { name: /^Rentas/ })).toHaveFocus();
        expect(JSON.parse(localStorage.getItem(keys('demo'))!)).toHaveLength(12);
    });

    it('una lista completa no ofrece añadir el símbolo actual hasta que haya espacio', () => {
        route.pathname = '/research/MSFT';
        route.ticker = 'MSFT';
        const values = Array.from({ length: 50 }, (_, i) => 'SYM' + i);
        localStorage.setItem(keys('demo'), JSON.stringify([{ tipo: 'lista', id: 'one', titulo: 'Rentas', tickers: values }]));
        render(<OpenStockTabs userId="demo" />);
        fireEvent.click(workspace().getByRole('button', { name: /^Rentas/ }));
        const panel = workspace().getByRole('group', { name: 'Rentas' });
        expect(panel).toHaveAccessibleDescription(/50 símbolos.*añadir MSFT/);
        expect(within(panel).queryByRole('button', { name: /Añadir MSFT/ })).toBeNull();
        fireEvent.click(within(panel).getByRole('button', { name: /Cerrar la pestaña SYM0 / }));
        fireEvent.click(within(panel).getByRole('button', { name: /Añadir MSFT/ }));
        expect(panel).not.toHaveAttribute('aria-describedby');
        expect(within(panel).getAllByRole('link')).toHaveLength(50);
        expect(within(panel).getAllByRole('link', { name: 'MSFT' })).toHaveLength(1);
    });
});
