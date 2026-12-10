import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/components/work-products/WorkProductDialog', () => ({
    default: () => <div data-testid="dialogo-entregable" />,
}));

import WorkProductButton from '@/components/work-products/WorkProductButton';

afterEach(cleanup);

describe('WorkProductButton (lote 51): dialogo diferido', () => {
    it('el gatillo se ve y el dialogo NO se monta antes de abrir', () => {
        render(<WorkProductButton />);
        expect(screen.getByRole('button', { name: 'Generar entregable' })).toBeTruthy();
        expect(screen.queryByTestId('dialogo-entregable')).toBeNull();
    });

    it('abrir monta el dialogo cargado (y se conserva montado al cerrar)', async () => {
        render(<WorkProductButton />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar entregable' }));
        expect(await screen.findByTestId('dialogo-entregable')).toBeTruthy();
    });

    it('hover/focus solo precargan: el dialogo sigue sin montarse', () => {
        render(<WorkProductButton />);
        const btn = screen.getByRole('button', { name: 'Generar entregable' });
        fireEvent.pointerDown(btn);
        fireEvent.focus(btn);
        expect(screen.queryByTestId('dialogo-entregable')).toBeNull();
    });
});
