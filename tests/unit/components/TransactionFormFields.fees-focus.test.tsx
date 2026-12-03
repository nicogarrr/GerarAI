import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { TransactionFormFields } from '@/components/portfolio/TransactionFormFields';

const base = {
    formData: { currency: 'EUR', type: 'buy' as const, quantity: '4', price: '100', fees: '9,99', date: '2026-12-01', notes: '' },
    onPatch: vi.fn(),
    currencyId: 'currency',
    onCancel: vi.fn(),
    saveLabel: 'Guardar cambios',
    loading: false,
};

describe('TransactionFormFields: error solo en Comisión', () => {
    it('enfoca el campo y enlaza el mensaje con el id prefijado de edición', () => {
        // Como en EditTransactionDialog (feesId="edit-fees"): el foco y el
        // aria-describedby deben usar el id real del input, no la clave 'fees'.
        render(<TransactionFormFields {...base} feesId="edit-fees" fieldErrors={{ fees: 'Comisión fuera de rango' }} />);
        const input = screen.getByLabelText(/Comisiones/);
        expect(input).toHaveAttribute('id', 'edit-fees');
        expect(input).toHaveAttribute('aria-invalid', 'true');
        expect(input).toHaveAttribute('aria-describedby', 'edit-fees-error');
        const mensaje = screen.getByRole('alert');
        expect(mensaje).toHaveAttribute('id', 'edit-fees-error');
        expect(mensaje).toHaveTextContent('Comisión fuera de rango');
        expect(document.activeElement).toBe(input);
    });

    it('sin error en comisión no hay aria-invalid ni mensaje ni foco', () => {
        render(<TransactionFormFields {...base} feesId="edit-fees" fieldErrors={{}} />);
        const input = screen.getByLabelText(/Comisiones/);
        expect(input).not.toHaveAttribute('aria-invalid');
        expect(input).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
        expect(document.activeElement).not.toBe(input);
    });
});
