import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// La divisa que trae el buscador (master) debe llegar al preset: ITX canónico
// (sin sufijo .MC) caería en USD si onSelect suelta stock.currency.
vi.mock('@/lib/actions/portfolio.actions', () => ({ addTransaction: vi.fn() }));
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
            <button type="button" onClick={() => onSelect({ symbol: 'ITX', name: 'Inditex', currency: 'EUR' })}>pick-itx</button>
            <button type="button" onClick={() => onSelect({ symbol: 'ITX', name: 'Inditex' })}>pick-itx-sin-divisa</button>
        </>
    ),
}));
import AddTransactionDialog from '@/components/portfolio/AddTransactionDialog';

describe('Nueva inversión: divisa que trae el buscador', () => {
    it('ITX con divisa EUR del master propone EUR, no el USD por defecto', () => {
        render(<AddTransactionDialog userId="u" onClose={() => {}} />);
        fireEvent.click(screen.getByText('pick-itx'));
        expect(screen.getByText(/Precio \(EUR\)/)).toBeInTheDocument();
        expect(screen.queryByText(/Precio \(USD\)/)).not.toBeInTheDocument();
    });

    it('ITX sin divisa en el buscador cae en el default honesto (USD)', () => {
        render(<AddTransactionDialog userId="u" onClose={() => {}} />);
        fireEvent.click(screen.getByText('pick-itx-sin-divisa'));
        expect(screen.getByText(/Precio \(USD\)/)).toBeInTheDocument();
    });
});
