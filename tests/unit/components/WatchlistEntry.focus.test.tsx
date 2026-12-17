import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { WatchlistEntry, WatchlistMembership } from '@/components/watchlist/WatchlistMembership';

function View({ symbol = 'AAA', phase, canRemove = true }: { symbol?: string; phase: string; canRemove?: boolean }) {
    return <WatchlistMembership>
        <a href="/watchlist?page=2">Siguiente</a>
        <table><tbody>{symbol &&
            <WatchlistEntry as="tr" key={phase} symbol={symbol}>
                <td>
                    <a href={`/research/${symbol}`}>{symbol}</a>
                    <details>
                        <summary>Opciones</summary>
                        <a href={`/research/${symbol}`}>Análisis</a>
                        <a href={`/research/${symbol}?view=financials`}>Finanzas</a>
                        <button type="button" aria-label={`Crear alerta para ${symbol}`}>Alerta</button>
                        <button type="button">Registrar compra</button>
                        {canRemove && <button type="button" aria-label={`Quitar ${symbol} de la watchlist`}>Quitar</button>}
                    </details>
                </td>
            </WatchlistEntry>
        }</tbody></table>
    </WatchlistMembership>;
}

describe('foco de Seguimiento al sustituir la fila por streaming', () => {
    it.each(['AAA', 'Opciones', 'Análisis', 'Finanzas', 'Alerta', 'Registrar compra', 'Quitar'])('mantiene %s y el estado del menú al resolver la cotización', async name => {
        const view = render(<View phase="inicial" />);
        if (name !== 'AAA') screen.getByText('Opciones').click();
        const original = screen.getByText(name);
        original.focus();
        view.rerender(<View phase="cierre" />);
        await Promise.resolve();
        expect(original).not.toBeInTheDocument();
        expect(screen.getByText(name)).toHaveFocus();
        view.rerender(<View phase="vivo" />);
        await Promise.resolve();
        expect(screen.getByText(name)).toHaveFocus();
        expect(screen.getByText('Opciones').closest('details')?.open).toBe(name !== 'AAA');
    });

    it.each(['BBB', ''])('no enfoca otra empresa al paginar o retirar una fila (%s)', async symbol => {
        const view = render(<View phase="inicial" />);
        screen.getByText('AAA').focus();
        view.rerender(<View phase="cambio" symbol={symbol} />);
        await Promise.resolve();
        expect(document.activeElement).toBe(document.body);
    });

    it('no sustituye una acción ausente por otra acción de la misma fila', async () => {
        const view = render(<View phase="inicial" />);
        screen.getByText('Opciones').click();
        screen.getByRole('button', { name: 'Quitar AAA de la watchlist' }).focus();
        view.rerender(<View phase="vivo" canRemove={false} />);
        await Promise.resolve();
        expect(document.activeElement).toBe(document.body);
    });

    it('respeta el foco que ya se movió a la paginación', async () => {
        const view = render(<View phase="inicial" />);
        screen.getByText('AAA').focus();
        view.rerender(<View phase="vivo" />);
        screen.getByText('Siguiente').focus();
        await Promise.resolve();
        expect(screen.getByText('Siguiente')).toHaveFocus();
    });
});
