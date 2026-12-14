import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import CombinedAlertPanel from '@/components/alerts/CombinedAlertPanel';
import { createCompoundAlertResult } from '@/lib/actions/alerts.actions';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createCompoundAlertResult: vi.fn(async () => ({ ok: true })),
}));
// Buscador simplificado que respeta el contrato invalid/describedBy real.
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: (props: {
        id: string;
        value: string;
        ariaLabel?: string;
        invalid?: boolean;
        describedBy?: string;
        onValueChange: (next: string) => void;
    }) => (
        <input
            id={props.id}
            aria-label={props.ariaLabel}
            aria-invalid={props.invalid || undefined}
            aria-describedby={props.invalid ? props.describedBy : undefined}
            value={props.value}
            onChange={(event) => props.onValueChange(event.target.value)}
        />
    ),
}));

describe('CombinedAlertPanel: validación del símbolo', () => {
    it('con el símbolo vacío no crea nada, marca el campo y le da el foco', async () => {
        render(<CombinedAlertPanel />);
        fireEvent.click(screen.getByRole('button', { name: 'Crear alerta' }));

        const symbol = screen.getByLabelText('Símbolo');
        expect(await screen.findByRole('alert')).toHaveTextContent(
            'Escribe el símbolo de la empresa antes de crear la alerta.',
        );
        expect(symbol).toHaveAttribute('aria-invalid', 'true');
        expect(symbol).toHaveAttribute('aria-describedby', 'compound-symbol-error');
        expect(symbol).toHaveFocus();
        expect(createCompoundAlertResult).not.toHaveBeenCalled();

        fireEvent.change(symbol, { target: { value: 'aapl' } });
        expect(screen.queryByRole('alert')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Crear alerta' }));
        expect(await screen.findByRole('status')).toHaveTextContent('Alerta creada');
        expect(createCompoundAlertResult).toHaveBeenCalledWith({
            symbol: 'AAPL',
            spec: { kind: 'ma_cross', fast: 20, slow: 50, direction: 'up' },
        });
    });
});
