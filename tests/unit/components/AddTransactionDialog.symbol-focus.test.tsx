import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const addTransaction = vi.fn();
vi.mock('@/lib/actions/portfolio.actions', () => ({ addTransaction: (...args: unknown[]) => addTransaction(...args) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ searchStocksWithStatus: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/ui/dialog', () => ({
    DialogContent: ({ children }: { children: React.ReactNode }) => <div role="dialog">{children}</div>,
    DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
    DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
}));
// Sin mock de TickerSearchInput: se verifica el cableado real invalid/describedBy.
import AddTransactionDialog from '@/components/portfolio/AddTransactionDialog';

describe('Nueva inversión: símbolo inválido con el buscador real', () => {
    it('marca el input real, lo enlaza con el mensaje y le da el foco aunque haya otro #symbol en la página', async () => {
        addTransaction.mockReset();
        // Otro formulario con el mismo id fijo, antes en el DOM (p. ej. el diálogo de editar).
        const decoy = document.createElement('input');
        decoy.id = 'symbol';
        document.body.prepend(decoy);
        try {
            render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
            const dialog = screen.getByRole('dialog');
            fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '1' } });
            fireEvent.change(screen.getByLabelText(/^Precio/), { target: { value: '10' } });
            fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
            const own = dialog.querySelector<HTMLInputElement>('#symbol')!;
            await waitFor(() => expect(own).toHaveAttribute('aria-invalid', 'true'));
            const message = document.getElementById(own.getAttribute('aria-describedby')!);
            expect(message).toHaveAttribute('role', 'alert');
            expect(own).toHaveFocus();
            expect(decoy).not.toHaveFocus();
            expect(addTransaction).not.toHaveBeenCalled();
            // Pin del orden del DOM: #symbol es el primer input del
            // formulario; el selector 'input' suelto es equivalente solo por
            // este orden, y si cambia hay que revisar el foco.
            expect(dialog.querySelector('form')!.querySelector('input')!.id).toBe('symbol');
        } finally {
            decoy.remove();
        }
    });
});
