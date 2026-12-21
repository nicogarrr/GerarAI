import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ request: vi.fn(), refresh: vi.fn(), invalidate: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: mocks.refresh }) }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'user-1' }) }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate: mocks.invalidate } }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => null }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));
vi.mock('@/components/portfolio/EditTransactionButton', async () => {
    const { useState } = await import('react');
    const { Dialog } = await import('@/components/ui/dialog');
    const { default: EditTransactionDialog } = await import('@/components/portfolio/EditTransactionDialog');
    function MockEditTransactionButton({ userId, transaction }: { userId: string; transaction: import('@/lib/actions/portfolio.actions').PortfolioTransaction }) {
            const [open, setOpen] = useState(false);
            return <><button onClick={() => setOpen(true)}>Editar {transaction.symbol}</button>
                <Dialog open={open} onOpenChange={setOpen}>
                    <EditTransactionDialog userId={userId} transaction={transaction} open={open} onOpenChange={setOpen} />
                </Dialog></>;
    }
    return { default: MockEditTransactionButton };
});

import PortfolioHistory from '@/components/portfolio/PortfolioHistory';
import { getPortfolioHistory } from '@/lib/actions/portfolio-history.actions';

const date = '2026-10-05';
const transaction = { id: 7, source: 'transaction', kind: 'buy', date, symbol: 'AAPL', name: 'Apple', quantity: 3, price: 10, currency: 'EUR', notes: 'Antes' };
const cashRows = [
    { id: 7, source: 'plan', kind: 'contribution', date, amount: 50, currency: 'EUR', notes: 'Plan 7' },
    { id: 7, source: 'broker', kind: 'contribution', date, amount: 100, currency: 'EUR', notes: 'Bróker 7' },
];

beforeEach(() => {
    vi.clearAllMocks();
    mocks.request.mockImplementation(async (path: string, opt: { method?: string } = {}) => {
        if (path.startsWith('/api/portfolio/history?') && !opt.method) return { items: [transaction, ...cashRows], total: 3, has_more: false, next_offset: null };
        if (opt.method === 'DELETE' || opt.method === 'PUT') return {};
        throw new Error('Petición inesperada en fixture sin red');
    });
});

async function showHistory() {
    const page = await getPortfolioHistory('user-1');
    render(<PortfolioHistory userId="user-1" page={page} />);
    return page;
}

describe('Historial: la identidad visual por fuente no cambia la identidad de edición', () => {
    it('solo la compra es borrable, aunque plan y bróker compartan su ID', async () => {
        const page = await showHistory();
        expect(new Set(page.items.map((row) => row.id)).size).toBe(3);
        expect(screen.getByText('Plan 7')).toBeInTheDocument();
        expect(screen.getByText('Bróker 7')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar transacción' }));
        const dialog = screen.getByRole('dialog', { name: 'Eliminar transacción' });
        expect(dialog).toHaveTextContent(/la compra de 3 AAPL/);
        expect(mocks.request).toHaveBeenCalledTimes(1);
        fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar' }));
        await waitFor(() => expect(mocks.request).toHaveBeenCalledWith('/api/portfolio/transactions/7', { method: 'DELETE' }));
        expect(mocks.request).toHaveBeenCalledTimes(2);
    });

    it('las notas editadas se envían al ID numérico de la compra, no a la key visual', async () => {
        await showHistory();
        fireEvent.click(screen.getByRole('button', { name: 'Editar AAPL' }));
        const dialog = screen.getByRole('dialog');
        const notes = within(dialog).getByLabelText('Notas (opcional)');
        expect(notes).toHaveValue('Antes');
        fireEvent.change(notes, { target: { value: 'Después' } });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Guardar cambios' }));
        await waitFor(() => expect(mocks.request).toHaveBeenCalledWith('/api/portfolio/transactions/7', expect.objectContaining({ method: 'PUT' })));
        const request = mocks.request.mock.calls.find(([, opt]) => opt.method === 'PUT');
        expect(JSON.parse(request?.[1].body)).toMatchObject({ notes: 'Después', action: 'buy', ticker: 'AAPL' });
        expect(mocks.request).toHaveBeenCalledTimes(2);
    });
});
