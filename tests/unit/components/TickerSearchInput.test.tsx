import { createRef } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const searchStocksWithStatus = vi.fn();
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => searchStocksWithStatus(q),
}));

import { TickerSearchInput } from '@/components/search/TickerSearchInput';

const stock = (symbol: string, name: string) => ({ symbol, name, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false });

/** Resuelve las promesas pendientes (respuesta del proveedor simulado y el
 *  chunk diferido del desplegable). */
async function flush() {
    await act(async () => {
        await vi.dynamicImportSettled();
        await vi.advanceTimersByTimeAsync(0);
    });
}

/** Escribe en el input con foco y deja pasar el debounce de 300 ms. */
async function typeAndSettle(input: HTMLElement, text: string) {
    act(() => {
        input.focus();
    });
    fireEvent.change(input, { target: { value: text } });
    await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
    });
    await flush();
}

describe('TickerSearchInput', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        searchStocksWithStatus.mockReset();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it('debounce: una sola búsqueda tras dejar de escribir, con el texto final', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon.com Inc')] });
        render(<TickerSearchInput />);
        const input = screen.getByRole('combobox');
        act(() => input.focus());
        fireEvent.change(input, { target: { value: 'A' } });
        fireEvent.change(input, { target: { value: 'AM' } });
        fireEvent.change(input, { target: { value: 'AMZ' } });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(299);
        });
        expect(searchStocksWithStatus).not.toHaveBeenCalled();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1);
        });
        await flush();
        expect(searchStocksWithStatus).toHaveBeenCalledTimes(1);
        expect(searchStocksWithStatus).toHaveBeenCalledWith('AMZ');
        expect(screen.getByRole('option', { name: /AMZN/ })).toBeInTheDocument();
        expect(input).toHaveAttribute('aria-expanded', 'true');
    });

    it('ArrowDown vuelve a abrir las sugerencias tras Escape sin otra consulta', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon')] });
        const onSelect = vi.fn();
        render(<TickerSearchInput onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AMZ');
        fireEvent.keyDown(input, { key: 'Escape' });
        expect(input).toHaveAttribute('aria-expanded', 'false');
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        expect(input).toHaveAttribute('aria-expanded', 'true');
        expect(input).toHaveAttribute('aria-activedescendant');
        expect(searchStocksWithStatus).toHaveBeenCalledTimes(1);
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AMZN' }));
    });

    it('ArrowUp al reabrir desplaza la opción activa después de montar el portal', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMZY', 'Amazon Income')],
        });
        const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
        try {
            render(<TickerSearchInput />);
            const input = screen.getByRole('combobox');
            await typeAndSettle(input, 'AMZ');
            fireEvent.keyDown(input, { key: 'Escape' });
            await flush();
            expect(screen.queryByRole('option')).not.toBeInTheDocument();
            scroll.mockClear();
            fireEvent.keyDown(input, { key: 'ArrowUp' });
            await flush();
            const active = screen.getByRole('option', { name: /AMZY/ });
            expect(input).toHaveAttribute('aria-activedescendant', active.id);
            expect(scroll.mock.instances).toContain(active);
            expect(input).toHaveFocus();
            expect(searchStocksWithStatus).toHaveBeenCalledTimes(1);
        } finally {
            scroll.mockRestore();
        }
    });

    it('error del proveedor ≠ "sin resultados": cada caso se dice distinto', async () => {
        searchStocksWithStatus.mockResolvedValueOnce({ status: 'error', stocks: [] });
        render(<TickerSearchInput />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'ZZZ');
        expect(screen.getByRole('alert')).toHaveTextContent('fallo del proveedor de datos');
        expect(screen.queryByText(/Sin resultados/)).not.toBeInTheDocument();

        searchStocksWithStatus.mockResolvedValueOnce({ status: 'ok', stocks: [] });
        await typeAndSettle(input, 'QQQQ');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('Sin resultados para «QQQQ».');
    });

    it('una respuesta tardía de una búsqueda vieja no pisa la lista actual (gate F215)', async () => {
        let resolveOld: (v: unknown) => void = () => {};
        searchStocksWithStatus
            .mockImplementationOnce(() => new Promise((r) => { resolveOld = r; }))
            .mockResolvedValueOnce({ status: 'ok', stocks: [stock('AAPL', 'Apple Inc')] });
        render(<TickerSearchInput />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'MSF');
        await typeAndSettle(input, 'AAP');
        expect(screen.getByRole('option', { name: /AAPL/ })).toBeInTheDocument();
        await act(async () => {
            resolveOld({ status: 'ok', stocks: [stock('MSFT', 'Microsoft Corp')] });
        });
        expect(screen.queryByRole('option', { name: /MSFT/ })).not.toBeInTheDocument();
        expect(screen.getByRole('option', { name: /AAPL/ })).toBeInTheDocument();
    });

    it('Enter elige la primera sugerencia, avisa al consumidor y no vuelve a abrir la lista', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon.com Inc'), stock('AMZA', 'Otro')] });
        const onSelect = vi.fn();
        const onValueChange = vi.fn();
        render(<TickerSearchInput onSelect={onSelect} onValueChange={onValueChange} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AMZ');
        screen.getByRole('option', { name: /AMZN/ });
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AMZN' }));
        expect(onValueChange).toHaveBeenLastCalledWith('AMZN');
        expect(input).toHaveValue('AMZN');
        expect(screen.queryByRole('option')).not.toBeInTheDocument();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1000);
        });
        // Elegir no dispara otra búsqueda con el símbolo elegido.
        expect(searchStocksWithStatus).toHaveBeenCalledTimes(1);
    });

    it('flechas mueven la opción activa (aria-activedescendant) y Escape cierra', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon.com Inc'), stock('AMD', 'Advanced Micro Devices')] });
        render(<TickerSearchInput />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        screen.getAllByRole('option');
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        const activeId = input.getAttribute('aria-activedescendant');
        expect(activeId).toBeTruthy();
        expect(document.getElementById(activeId!)).toHaveTextContent('AMD');
        fireEvent.keyDown(input, { key: 'Escape' });
        expect(screen.queryByRole('option')).not.toBeInTheDocument();
        expect(input).toHaveAttribute('aria-expanded', 'false');
    });

    it('Enter con la búsqueda resuelta y sin sugerencias avisa al consumidor con el texto; en vuelo, no', async () => {
        const onEnter = vi.fn();
        searchStocksWithStatus.mockResolvedValueOnce({ status: 'ok', stocks: [] });
        render(<TickerSearchInput onEnterWithoutResults={onEnter} />);
        const input = screen.getByRole('combobox');
        // Antes de que termine la búsqueda (debounce pendiente) Enter no actúa.
        act(() => { input.focus(); });
        fireEvent.change(input, { target: { value: ' kkr ' } });
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onEnter).not.toHaveBeenCalled();
        await act(async () => { await vi.advanceTimersByTimeAsync(300); });
        await flush();
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onEnter).toHaveBeenCalledWith('kkr');

        // Proveedor caído: también es «sin sugerencias».
        searchStocksWithStatus.mockResolvedValueOnce({ status: 'error', stocks: [] });
        await typeAndSettle(input, 'ZZZ');
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onEnter).toHaveBeenLastCalledWith('ZZZ');
    });

    it('Enter con sugerencias sigue eligiendo la primera, no el texto', async () => {
        const onEnter = vi.fn();
        const onSelect = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon.com Inc')] });
        render(<TickerSearchInput onEnterWithoutResults={onEnter} onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'ama');
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AMZN' }));
        expect(onEnter).not.toHaveBeenCalled();
    });

    it('flechas, Escape e Intro durante la composición no navegan ni confirman una sugerencia', async () => {
        const onSelect = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'Advanced Micro Devices')] });
        render(<TickerSearchInput onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        const active = input.getAttribute('aria-activedescendant');
        expect(active).toBeTruthy();
        for (const key of ['ArrowDown', 'Escape', 'Enter']) {
            expect(fireEvent.keyDown(input, { key, isComposing: true })).toBe(true);
        }
        // Algunos navegadores notifican el final de composición con 229.
        expect(fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 })).toBe(true);
        expect(input).toHaveFocus();
        expect(input).toHaveAttribute('aria-expanded', 'true');
        expect(input).toHaveAttribute('aria-activedescendant', active);
        expect(onSelect).not.toHaveBeenCalled();
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ symbol: 'AMZN' }));
    });

    it('Intro con la primera sugerencia ya seguida elige la primera elegible', async () => {
        const onSelect = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'Advanced Micro Devices')] });
        render(<TickerSearchInput disabledSymbols={['AMZN']} onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        screen.getAllByRole('option');
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ symbol: 'AMD' }));
        expect(input).toHaveValue('AMD');
    });

    it('las flechas saltan las filas ya seguidas sin sacar el foco del campo', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'Advanced Micro Devices'), stock('AMG', 'Affiliated Managers')] });
        render(<TickerSearchInput disabledSymbols={['AMZN', 'AMG']} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        screen.getAllByRole('option');
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        let activeId = input.getAttribute('aria-activedescendant');
        expect(activeId).toBeTruthy();
        expect(document.getElementById(activeId!)).toHaveTextContent('AMD');
        // La fila seguida existe y se anuncia como no elegible, pero nunca activa.
        const followed = screen.getByRole('option', { name: /AMZN/ });
        expect(followed).toHaveAttribute('aria-disabled', 'true');
        fireEvent.keyDown(input, { key: 'ArrowUp' });
        activeId = input.getAttribute('aria-activedescendant');
        expect(document.getElementById(activeId!)).toHaveTextContent('AMD');
        expect(document.activeElement).toBe(input);
    });

    it('con TODAS las sugerencias ya seguidas, Intro no elige ni invoca el alta manual y las flechas no mueven la activa', async () => {
        const onSelect = vi.fn();
        const onEnter = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'Advanced Micro Devices')] });
        render(<TickerSearchInput disabledSymbols={['AMZN', 'AMD']} onSelect={onSelect} onEnterWithoutResults={onEnter} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        screen.getAllByRole('option');
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).not.toHaveBeenCalled();
        expect(onEnter).not.toHaveBeenCalled();
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        expect(input).not.toHaveAttribute('aria-activedescendant');
    });

    it('si la activa deja de ser elegible con la lista abierta, campo y lista sueltan la selección a la vez y la navegación sigue', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'Advanced Micro Devices')] });
        const onSelect = vi.fn();
        const { rerender } = render(<TickerSearchInput disabledSymbols={[]} onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'AM');
        screen.getAllByRole('option');
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        const activeId = input.getAttribute('aria-activedescendant');
        expect(document.getElementById(activeId!)).toHaveTextContent('AMZN');
        expect(screen.getByRole('option', { name: /AMZN/ })).toHaveAttribute('aria-selected', 'true');
        // Cambio dinámico con la lista abierta: AMZN pasa a seguirse.
        rerender(<TickerSearchInput disabledSymbols={['AMZN']} onSelect={onSelect} />);
        expect(input).not.toHaveAttribute('aria-activedescendant');
        expect(screen.getByRole('option', { name: /AMZN/ })).toHaveAttribute('aria-selected', 'false');
        expect(screen.getByRole('option', { name: /AMZN/ })).toHaveAttribute('aria-disabled', 'true');
        expect(document.querySelector('.bg-gray-700')).toBeNull();
        // Navegación tras el cambio: la flecha retoma desde la última posición y salta la no elegible.
        fireEvent.keyDown(input, { key: 'ArrowDown' });
        const nextId = input.getAttribute('aria-activedescendant');
        expect(document.getElementById(nextId!)).toHaveTextContent('AMD');
        expect(screen.getByRole('option', { name: /AMD/ })).toHaveAttribute('aria-selected', 'true');
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(onSelect).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ symbol: 'AMD' }));
    });

    it('la confirmación externa comparte la regla para sugerencias deshabilitadas, incluso sin lista abierta', async () => {
        const submitRef = createRef<() => void>();
        const onSelect = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon'), stock('AMD', 'AMD')] });
        render(<TickerSearchInput defaultValue="AM" disabledSymbols={['AMZN']} submitRef={submitRef} onSelect={onSelect} />);
        await act(async () => { submitRef.current?.(); });
        expect(onSelect).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ symbol: 'AMD' }));
    });

    it('click en una sugerencia del desplegable diferido elige esa opcion (costura onChoose)', async () => {
        const onSelect = vi.fn();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('AMZN', 'Amazon.com Inc'), stock('AMD', 'Advanced Micro Devices')] });
        render(<TickerSearchInput onSelect={onSelect} />);
        const input = screen.getByRole('combobox');
        await typeAndSettle(input, 'am');
        fireEvent.click(screen.getByRole('option', { name: /AMD/ }));
        expect(onSelect).toHaveBeenCalledTimes(1);
        expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AMD' }));
        expect(input).toHaveValue('AMD');
    });
});
