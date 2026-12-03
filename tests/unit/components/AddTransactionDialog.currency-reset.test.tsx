import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const addTransaction = vi.fn();
vi.mock('@/lib/actions/portfolio.actions', () => ({ addTransaction: (...args: unknown[]) => addTransaction(...args) }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/ui/dialog', () => ({
    DialogContent: ({ children }: { children: React.ReactNode }) => <div role="dialog">{children}</div>,
    DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
    DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
}));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ onSelect }: { onSelect: (s: { symbol: string; name: string; currency?: string }) => void }) => (
        <>
            <button type="button" onClick={() => onSelect({ symbol: 'VOLV-B.ST', name: 'Volvo', currency: 'SEK' })}>pick-volvo</button>
            <button type="button" onClick={() => onSelect({ symbol: 'NOVO-B.CO', name: 'Novo Nordisk', currency: 'DKK' })}>pick-novo</button>
        </>
    ),
}));
// Arnés: la divisa elegida a mano y los campos mínimos, sin el Select real.
// Lo pineado es el estado currencyChosen del DIÁLOGO, no el Select.
vi.mock('@/components/portfolio/TransactionFormFields', () => ({
    TransactionFormFields: ({ formData, onPatch, onCurrencyChange }: {
        formData: { currency: string; quantity: string; price: string };
        onPatch: (patch: Record<string, string>) => void;
        onCurrencyChange?: (currency: string) => void;
    }) => (
        <>
            <span data-testid="currency-shown">{formData.currency}</span>
            <button type="button" onClick={() => onCurrencyChange?.('EUR')}>choose-eur</button>
            <input aria-label="Cantidad" value={formData.quantity} onChange={(e) => onPatch({ quantity: e.target.value })} />
            <input aria-label="Precio" value={formData.price} onChange={(e) => onPatch({ price: e.target.value })} />
        </>
    ),
}));
import AddTransactionDialog from '@/components/portfolio/AddTransactionDialog';

describe('Nueva inversión: la divisa elegida a mano no sobrevive a un guardado', () => {
    it('tras guardar, la divisa vuelve a seguir al ticker (pin de setCurrencyChosen(false))', async () => {
        addTransaction.mockResolvedValue(undefined);
        render(<AddTransactionDialog userId="u" onClose={() => {}} />);
        fireEvent.click(screen.getByText('pick-volvo'));
        expect(screen.getByTestId('currency-shown')).toHaveTextContent('SEK');
        fireEvent.click(screen.getByText('choose-eur'));
        expect(screen.getByTestId('currency-shown')).toHaveTextContent('EUR');
        // Elegida a mano: otro ticker ya no la cambia.
        fireEvent.click(screen.getByText('pick-novo'));
        expect(screen.getByTestId('currency-shown')).toHaveTextContent('EUR');

        fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '1' } });
        fireEvent.change(screen.getByLabelText('Precio'), { target: { value: '10' } });
        fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
        await waitFor(() => expect(addTransaction).toHaveBeenCalledTimes(1));

        // Tras el guardado el formulario se reinicia: la divisa vuelve a
        // seguir al ticker. Con el mutante (sin setCurrencyChosen(false))
        // seguiría clavada en EUR.
        fireEvent.click(screen.getByText('pick-volvo'));
        expect(screen.getByTestId('currency-shown')).toHaveTextContent('SEK');
    });
});
