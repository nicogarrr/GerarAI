import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/components/work-products/WorkProductDialog', async () => ({
    // DialogClose cierra de verdad via el contexto de Radix (onOpenChange(false)).
    default: () => {
        const { DialogClose } = mockDialog;
        return (
            <div data-testid="dialogo-entregable">
                <DialogClose data-testid="cierra-dialogo" />
            </div>
        );
    },
}));

const mockDialog = await vi.hoisted(async () => vi.importActual<typeof import('@/components/ui/dialog')>('@/components/ui/dialog'));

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

    it('cerrar NO desmonta el dialogo: lo escrito se conserva (pin del auditor)', async () => {
        // Si el guard fuera `open &&`, al cerrar se desmontaria y el usuario
        // perderia lo escrito; el hook promete conservarlo (openedOnce).
        render(<WorkProductButton />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar entregable' }));
        expect(await screen.findByTestId('dialogo-entregable')).toBeTruthy();
        fireEvent.click(screen.getByTestId('cierra-dialogo'));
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
