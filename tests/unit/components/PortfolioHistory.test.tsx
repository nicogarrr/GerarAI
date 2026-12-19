/**
 * Historial único de Movimientos: una sola lista del servidor con compras,
 * ventas, aportaciones y retiradas; filtros y paginación en la URL; ISIN
 * copiable o ausencia declarada; bruto/neto/comisiones/FX tal cual los
 * manda el servidor, sin derivar importes en el cliente.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ deleteTransaction: vi.fn() }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => <button>Añadir</button> }));
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => <button>Importar IBKR</button> }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/portfolio/EditTransactionButton', () => ({
    default: ({ transaction }: { transaction: { symbol: string; notes?: string } }) => (
        <button>Editar {transaction.symbol} {transaction.notes}</button>
    ),
}));

import PortfolioHistory, { describeHistoryDeletion } from '@/components/portfolio/PortfolioHistory';
import { parseHistoryKind, historyHref } from '@/components/portfolio/portfolio-history';
import type { PortfolioHistoryItem, PortfolioHistoryPage } from '@/lib/actions/portfolio-history.actions';

const item = (over: Partial<PortfolioHistoryItem> = {}): PortfolioHistoryItem => ({
    id: 'transaction-1', transactionId: '1', source: 'transaction', kind: 'buy', date: '2026-01-15', symbol: 'AAPL', name: 'Apple Inc.',
    isin: 'US0378331005', quantity: 3, price: 10.5, gross: 31.5, net: 32.5,
    fees: 1, currency: 'EUR', fxRate: null, amount: null, notes: '', ...over,
});
const page = (over: Partial<PortfolioHistoryPage> = {}): PortfolioHistoryPage => ({
    items: [item()], total: 1, hasMore: false, nextOffset: null,
    kind: 'all', offset: 0, limit: 50, ...over,
});

describe('PortfolioHistory: lista única', () => {
    it('pinta compra, aportación y retirada en la misma lista con sus importes', () => {
        render(<PortfolioHistory userId="u" page={page({
            total: 3,
            items: [
                item(),
                item({ id: 'c1', kind: 'contribution', symbol: null, name: null, isin: null, quantity: null, price: null, gross: null, net: null, fees: null, amount: 500, date: '2026-01-10' }),
                item({ id: 'w1', kind: 'withdrawal', symbol: null, name: null, isin: null, quantity: null, price: null, gross: null, net: null, fees: null, amount: -200, date: '2026-01-05' }),
            ],
        })} />);
        expect(screen.getByText('Compra')).toBeInTheDocument();
        expect(screen.getByText('Aportación')).toBeInTheDocument();
        expect(screen.getByText('Retirada')).toBeInTheDocument();
        expect(screen.getByText(/500,00/)).toBeInTheDocument();
        expect(screen.getByText(/-200,00/)).toBeInTheDocument(); // retirada: flujo firmado negativo
        // Titular neto rotulado y bruto en el detalle, con comisión.
        expect(screen.getByText('neto')).toBeInTheDocument();
        expect(screen.getByText(/Bruto 31,50/)).toBeInTheDocument();
        expect(screen.getByText(/Comisión 1,00/)).toBeInTheDocument();
        expect(screen.getByText('Apple Inc.')).toBeInTheDocument();
    });

    it('sin neto, el titular es el bruto rotulado; el FX se muestra si existe', () => {
        render(<PortfolioHistory userId="u" page={page({
            items: [item({ net: null, currency: 'USD', fxRate: 0.92 })],
        })} />);
        expect(screen.getByText('bruto')).toBeInTheDocument();
        expect(screen.getByText(/Tipo de cambio 0,92/)).toBeInTheDocument();
    });

    it('compra/venta se puede editar con sus notas; la nota se pinta', () => {
        render(<PortfolioHistory userId="u" page={page({
            items: [item({ notes: 'Compra mensual' })],
        })} />);
        expect(screen.getByRole('button', { name: /Editar AAPL Compra mensual/ })).toBeInTheDocument();
        expect(screen.getByText('Compra mensual')).toBeInTheDocument();
    });

    it('sin divisa válida el importe se omite, nunca se supone USD', () => {
        render(<PortfolioHistory userId="u" page={page({
            items: [item({ currency: null })],
        })} />);
        expect(screen.queryByText(/US\$/)).not.toBeInTheDocument();
        expect(screen.getByText('—')).toBeInTheDocument();
    });
});

describe('PortfolioHistory: ISIN', () => {
    it('copia el ISIN y da feedback', async () => {
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
        render(<PortfolioHistory userId="u" page={page()} />);
        fireEvent.click(screen.getByRole('button', { name: /Copiar ISIN US0378331005/ }));
        await waitFor(() => expect(screen.getByText('ISIN copiado')).toBeInTheDocument());
        expect(writeText).toHaveBeenCalledWith('US0378331005');
    });

    it('sin ISIN registrado se dice, no se inventa', () => {
        render(<PortfolioHistory userId="u" page={page({ items: [item({ isin: null })] })} />);
        expect(screen.getByText(/ISIN no registrado/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /Copiar ISIN/ })).not.toBeInTheDocument();
    });
});

describe('PortfolioHistory: filtros y paginación en la URL', () => {
    it('los cinco filtros enlazan con kind y marcan el activo', () => {
        render(<PortfolioHistory userId="u" page={page({ kind: 'contribution' })} />);
        const expected: Array<[string, string]> = [
            ['Todo', '/portfolio?tab=movimientos'],
            ['Compras', '/portfolio?tab=movimientos&kind=buy'],
            ['Ventas', '/portfolio?tab=movimientos&kind=sell'],
            ['Aportaciones', '/portfolio?tab=movimientos&kind=contribution'],
            ['Retiradas', '/portfolio?tab=movimientos&kind=withdrawal'],
        ];
        for (const [label, href] of expected) {
            expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', href);
        }
        expect(screen.getByRole('link', { name: 'Aportaciones' })).toHaveAttribute('aria-current', 'page');
    });

    it('siguiente usa next_offset del servidor y conserva el filtro', () => {
        render(<PortfolioHistory userId="u" page={page({
            kind: 'buy', total: 120, offset: 50, hasMore: true, nextOffset: 100,
        })} />);
        expect(screen.getByRole('link', { name: 'Siguientes' }))
            .toHaveAttribute('href', '/portfolio?tab=movimientos&kind=buy&historyOffset=100');
        expect(screen.getByRole('link', { name: 'Anteriores' }))
            .toHaveAttribute('href', '/portfolio?tab=movimientos&kind=buy');
        expect(screen.getByText(/51-51 de 120/)).toBeInTheDocument();
    });

    it('parseHistoryKind acepta el alias viejo type y descarta valores raros', () => {
        expect(parseHistoryKind({ kind: 'withdrawal' })).toBe('withdrawal');
        expect(parseHistoryKind({ type: 'sell' })).toBe('sell');
        expect(parseHistoryKind({ kind: 'dividend' })).toBe('all');
        expect(parseHistoryKind({})).toBe('all');
        expect(historyHref('all')).toBe('/portfolio?tab=movimientos');
    });
});

describe('PortfolioHistory: estados', () => {
    it('error de lectura no se pinta como historial vacío', () => {
        render(<PortfolioHistory userId="u" page={page({ items: [], total: 0 })} error="caído" />);
        expect(screen.getByRole('alert')).toHaveTextContent(/No pudimos cargar tu historial/);
        expect(screen.queryByText(/Aún no tienes movimientos/)).not.toBeInTheDocument();
    });

    it('filtro sin resultados lo dice sin ofrecer la primera página', () => {
        render(<PortfolioHistory userId="u" page={page({ items: [], total: 0, kind: 'withdrawal' })} />);
        expect(screen.getByText(/Ningún movimiento de este tipo/)).toBeInTheDocument();
    });

    it('sin historial ofrece añadir o importar', () => {
        render(<PortfolioHistory userId="u" page={page({ items: [], total: 0 })} />);
        expect(screen.getByText(/Aún no tienes movimientos/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Añadir' })).toBeInTheDocument();
    });

    it('el diálogo de borrado nombra el movimiento exacto', () => {
        expect(describeHistoryDeletion(item())).toMatch(/la compra de 3 AAPL/);
        expect(describeHistoryDeletion(undefined)).toMatch(/Eliminar este movimiento/);
    });
});
