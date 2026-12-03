import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    refresh: vi.fn(),
    searchStocksWithStatus: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: mocks.refresh }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => mocks.searchStocksWithStatus(q),
}));

import { OrderTicket } from '@/components/paper-trading/OrderTicket';

import type { SubmitFill } from '@/components/paper-trading/submit';

function setup() {
    const submitFill = vi.fn<SubmitFill>();
    render(<OrderTicket submitFill={submitFill} />);
    return { submitFill, form: screen.getByRole('form', { name: 'Registrar operación simulada' }) };
}
function fill(values: { symbol?: string; name?: string; quantity?: string; price?: string }) {
    const { symbol = 'ASTS', name = 'AST SpaceMobile', quantity = '10', price = '40,50' } = values;
    fireEvent.change(screen.getByLabelText('Símbolo'), { target: { value: symbol } });
    fireEvent.change(screen.getByLabelText('Nombre'), { target: { value: name } });
    fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: quantity } });
    fireEvent.change(screen.getByLabelText('Precio por acción'), { target: { value: price } });
}

describe('Ticket de operación: errores accesibles', () => {
    it('símbolo vacío: marca el campo, enlaza el aviso y le da el foco', () => {
        const { submitFill, form } = setup();
        fill({ symbol: '' });
        fireEvent.submit(form);
        const alert = screen.getByRole('alert');
        const symbol = screen.getByLabelText('Símbolo');
        expect(symbol).toHaveAttribute('aria-invalid', 'true');
        expect(symbol.getAttribute('aria-describedby')).toBe(alert.id);
        expect(symbol).toHaveFocus();
        expect(screen.getByLabelText('Nombre')).not.toHaveAttribute('aria-invalid');
        expect(submitFill).not.toHaveBeenCalled();
    });

    it('cantidad inválida: marca la cantidad y conserva el enlace a su unidad', () => {
        const { form } = setup();
        fill({ quantity: '0' });
        fireEvent.submit(form);
        const quantity = screen.getByLabelText('Cantidad');
        expect(quantity).toHaveAttribute('aria-invalid', 'true');
        const ids = quantity.getAttribute('aria-describedby')!.split(' ');
        expect(ids).toContain(screen.getByRole('alert').id);
        expect(ids.length).toBe(2);
        expect(quantity).toHaveFocus();
    });

    it('precio inválido marca el precio y no la cantidad', () => {
        const { form } = setup();
        fill({ price: 'abc' });
        fireEvent.submit(form);
        expect(screen.getByLabelText('Precio por acción')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Precio por acción')).toHaveFocus();
        expect(screen.getByLabelText('Cantidad')).not.toHaveAttribute('aria-invalid');
        expect(screen.getByLabelText('Cantidad').getAttribute('aria-describedby')).not.toContain('error');
    });

    it('al editar cualquier campo el error y su marca desaparecen', () => {
        const { form } = setup();
        fill({ symbol: '' });
        fireEvent.submit(form);
        fireEvent.change(screen.getByLabelText('Símbolo'), { target: { value: 'ASTS' } });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByLabelText('Símbolo')).not.toHaveAttribute('aria-invalid');
        expect(screen.getByLabelText('Símbolo')).not.toHaveAttribute('aria-describedby');
    });
});
