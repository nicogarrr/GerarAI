import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useRef } from 'react';

import TickerSearchResultsPopover from '@/components/search/TickerSearchResultsPopover';

afterEach(cleanup);

const stock = (symbol: string, name: string) => ({ symbol, name }) as unknown as StockWithWatchlistStatus;

const Harness = (props: Partial<Parameters<typeof TickerSearchResultsPopover>[0]>) => {
    const anchorRef = useRef<HTMLDivElement>(null);
    return (
        <>
            <div ref={anchorRef} />
            <TickerSearchResultsPopover
                anchorRef={anchorRef}
                open
                onOpenChange={vi.fn()}
                listMaxHeight={null}
                listId="buscador"
                results={[stock('ASTS', 'AST SpaceMobile, Inc.'), stock('SAN', 'Banco Santander, S.A.')]}
                active={1}
                disabled={false}
                disabledSymbols={[]}
                onChoose={vi.fn()}
                {...props}
            />
        </>
    );
};

describe('TickerSearchResultsPopover (lote 52)', () => {
    it('lista las sugerencias como listbox con la activa marcada', async () => {
        render(<Harness />);
        const listbox = await screen.findByRole('listbox', { name: 'Empresas' });
        expect(listbox).toBeTruthy();
        const options = screen.getAllByRole('option');
        expect(options).toHaveLength(2);
        expect(options[0].textContent).toContain('ASTS');
        expect(options[1].textContent).toContain('SAN');
        expect(options[1].getAttribute('aria-selected')).toBe('true');
        expect(options[0].getAttribute('aria-selected')).toBe('false');
    });

    it('elegir una opcion llama a onChoose con ESE valor', async () => {
        const onChoose = vi.fn();
        render(<Harness onChoose={onChoose} />);
        fireEvent.click(await screen.findByRole('option', { name: /SAN/ }));
        expect(onChoose).toHaveBeenCalledTimes(1);
        expect(onChoose.mock.calls[0][0]).toMatchObject({ symbol: 'SAN' });
    });

    it('un valor ya seguido aparece deshabilitado con el sufijo y no se puede elegir', async () => {
        const onChoose = vi.fn();
        render(<Harness disabledSymbols={['SAN']} onChoose={onChoose} />);
        const option = await screen.findByRole('option', { name: /SAN · Siguiendo/ });
        expect(option).toBeDisabled();
        fireEvent.click(option);
        expect(onChoose).not.toHaveBeenCalled();
        expect((await screen.findAllByRole('option'))[0]).toBeEnabled();
    });

    it('cerrado no pinta listbox', () => {
        render(<Harness open={false} />);
        expect(screen.queryByRole('listbox')).toBeNull();
    });

    it('con disabled global ninguna opcion se puede elegir', async () => {
        const onChoose = vi.fn();
        render(<Harness disabled onChoose={onChoose} />);
        const options = await screen.findAllByRole('option');
        options.forEach((o) => expect(o).toBeDisabled());
        fireEvent.click(options[0]);
        expect(onChoose).not.toHaveBeenCalled();
    });

    it('pointerdown en una opcion no roba el foco del input (preventDefault)', async () => {
        render(<Harness />);
        const option = (await screen.findAllByRole('option'))[0];
        const event = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
        fireEvent(option, event);
        expect(event.defaultPrevented).toBe(true);
    });

    it('con dropdownSide forzado la lista usa el tope de altura medido', async () => {
        render(<Harness dropdownSide="bottom" listMaxHeight={123} />);
        const listbox = await screen.findByRole('listbox', { name: 'Empresas' });
        expect(listbox.style.maxHeight).toBe('123px');
    });
});
