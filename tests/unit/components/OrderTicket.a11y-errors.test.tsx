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
    it('cantidad no numérica marca la cantidad y no el precio', () => {
        const { form } = setup();
        fill({ quantity: 'abc' });
        fireEvent.submit(form);
        expect(screen.getByLabelText('Cantidad')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Cantidad')).toHaveFocus();
        expect(screen.getByLabelText('Precio por acción')).not.toHaveAttribute('aria-invalid');
    });

    it('precio cero marca el precio y no la cantidad', () => {
        const { form } = setup();
        fill({ price: '0' });
        fireEvent.submit(form);
        expect(screen.getByLabelText('Precio por acción')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Precio por acción')).toHaveFocus();
        expect(screen.getByLabelText('Cantidad')).not.toHaveAttribute('aria-invalid');
    });

    it('fecha de ejecución vacía marca la fecha y no el precio', () => {
        const { form } = setup();
        fill({});
        fireEvent.change(screen.getByLabelText('Fecha de ejecución'), { target: { value: '' } });
        fireEvent.submit(form);
        expect(screen.getByLabelText('Fecha de ejecución')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Fecha de ejecución')).toHaveFocus();
        expect(screen.getByLabelText('Precio por acción')).not.toHaveAttribute('aria-invalid');
    });

    it('nombre vacío marca el nombre, no el símbolo', () => {
        const { form } = setup();
        fill({ name: ' ' });
        fireEvent.submit(form);
        const name = screen.getByLabelText('Nombre');
        expect(name).toHaveAttribute('aria-invalid', 'true');
        expect(name.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
        expect(name).toHaveFocus();
        expect(screen.getByLabelText('Símbolo')).not.toHaveAttribute('aria-invalid');
    });

    it('fecha de ejecución futura marca la fecha y no el precio', () => {
        const { form } = setup();
        fill({});
        fireEvent.change(screen.getByLabelText('Fecha de ejecución'), { target: { value: '2999-01-01T10:00' } });
        fireEvent.submit(form);
        const executed = screen.getByLabelText('Fecha de ejecución');
        expect(executed).toHaveAttribute('aria-invalid', 'true');
        expect(executed.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
        expect(executed).toHaveFocus();
        expect(screen.getByLabelText('Precio por acción')).not.toHaveAttribute('aria-invalid');
    });

    describe('opciones', () => {
        function setupOption() {
            const ctx = setup();
            fireEvent.click(screen.getByRole('button', { name: /opci/i }));
            return ctx;
        }
        function fillOption() {
            fireEvent.change(screen.getByLabelText('Subyacente'), { target: { value: 'ASTS' } });
            fireEvent.change(screen.getByLabelText('Nombre'), { target: { value: 'AST SpaceMobile' } });
            fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '1' } });
            fireEvent.change(screen.getByLabelText('Prima por acción'), { target: { value: '1,5' } });
        }
        it('strike vacío marca el strike y no el vencimiento', () => {
            const { form } = setupOption();
            fillOption();
            fireEvent.change(screen.getByLabelText('Vencimiento'), { target: { value: '2999-01-15' } });
            fireEvent.submit(form);
            const strike = screen.getByLabelText('Strike');
            expect(strike).toHaveAttribute('aria-invalid', 'true');
            expect(strike.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
            expect(strike).toHaveFocus();
            expect(screen.getByLabelText('Vencimiento')).not.toHaveAttribute('aria-invalid');
        });
        it('strike no positivo marca el strike', () => {
            const { form } = setupOption();
            fillOption();
            fireEvent.change(screen.getByLabelText('Strike'), { target: { value: '0' } });
            fireEvent.change(screen.getByLabelText('Vencimiento'), { target: { value: '2999-01-15' } });
            fireEvent.submit(form);
            expect(screen.getByLabelText('Strike')).toHaveAttribute('aria-invalid', 'true');
            expect(screen.getByLabelText('Strike')).toHaveFocus();
            expect(screen.getByLabelText('Vencimiento')).not.toHaveAttribute('aria-invalid');
        });
        it('contrato ya vencido marca el vencimiento', () => {
            const { form } = setupOption();
            fillOption();
            fireEvent.change(screen.getByLabelText('Strike'), { target: { value: '50' } });
            fireEvent.change(screen.getByLabelText('Vencimiento'), { target: { value: '2020-01-17' } });
            fireEvent.submit(form);
            expect(screen.getByLabelText('Vencimiento')).toHaveAttribute('aria-invalid', 'true');
            expect(screen.getByLabelText('Vencimiento')).toHaveFocus();
            expect(screen.getByLabelText('Strike')).not.toHaveAttribute('aria-invalid');
        });
        it('vencimiento vacío marca el vencimiento y no el strike', () => {
            const { form } = setupOption();
            fillOption();
            fireEvent.change(screen.getByLabelText('Strike'), { target: { value: '50' } });
            fireEvent.submit(form);
            const expiry = screen.getByLabelText('Vencimiento');
            expect(expiry).toHaveAttribute('aria-invalid', 'true');
            expect(expiry.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id);
            expect(expiry).toHaveFocus();
            expect(screen.getByLabelText('Strike')).not.toHaveAttribute('aria-invalid');
        });
    });
});
