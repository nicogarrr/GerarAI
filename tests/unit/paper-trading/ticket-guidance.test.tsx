import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { OrderTicket } from '@/components/paper-trading/OrderTicket';
import type { DemoPositionView, DemoStateView } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: (p: {
    id: string; value: string; ariaLabel: string; onValueChange: (v: string) => void;
    onSelect: (stock: { symbol: string; name: string }) => void;
}) => <><input id={p.id} aria-label={p.ariaLabel} value={p.value} onChange={e => p.onValueChange(e.target.value)} />
    <button type="button" onClick={() => p.onSelect({ symbol: 'MSFT', name: 'Microsoft' })}>Select Microsoft</button></> }));

const position: DemoPositionView = { instrumentKey: 'A:MSFT', name: 'Microsoft', kind: 'accion', currency: 'USD', quantity: 2, avgCost: 100, realizedPnl: 0, optionExpiry: null, optionBadge: null };
const account: DemoStateView = { cashEUR: 1000, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [position], violations: [], notices: [] };

beforeEach(() => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});
afterEach(() => { vi.unstubAllGlobals(); });

describe('la guía del ticket: saldo y posición reales, nunca inventados', () => {
    it('con el símbolo en cartera, la guía muestra la posición que tienes', () => {
        render(<LocaleProvider locale="en"><OrderTicket submitFill={vi.fn()} account={account} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Select Microsoft' }));
        fireEvent.click(screen.getByRole('button', { name: /USD/ }));
        // Cifra real de ESA divisa: 500 USD, no el saldo EUR (reserva auditor #6573).
        expect(screen.getByText(/Available cash: \$500\.00/)).toBeInTheDocument();
        expect(screen.queryByText(/Available cash: €1,000\.00/)).toBeNull();
        expect(screen.getByText(/Position in USD: 2/)).toBeInTheDocument();
        expect(screen.queryByText(/No position in/)).toBeNull();
    });

    it('con un símbolo que no tienes, la guía dice que no hay posición (no se inventa)', () => {
        render(<LocaleProvider locale="en"><OrderTicket submitFill={vi.fn()} account={account} /></LocaleProvider>);
        const input = screen.getByLabelText(/symbol/i, { selector: 'input' });
        fireEvent.change(input, { target: { value: 'AAPL' } });
        fireEvent.click(screen.getByRole('button', { name: /USD/ }));
        expect(screen.getByText(/No position in USD/)).toBeInTheDocument();
    });

    it('la posición se reconoce en la divisa elegida: EUR no muestra la posición en USD', () => {
        render(<LocaleProvider locale="en"><OrderTicket submitFill={vi.fn()} account={account} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Select Microsoft' }));
        fireEvent.click(screen.getByRole('button', { name: /EUR/ }));
        expect(screen.getByText(/No position in EUR/)).toBeInTheDocument();
        // Cifra real de ESA divisa: 1.000 EUR, no el saldo USD (reserva auditor #6573).
        expect(screen.getByText(/Available cash: €1,000\.00/)).toBeInTheDocument();
        expect(screen.queryByText(/Available cash: \$500\.00/)).toBeNull();
    });
});
