import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { OrderTicket } from '@/components/paper-trading/OrderTicket';
import { clientOrderIdAfter } from '@/components/paper-trading/submit';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: (p: {
    id: string; value: string; ariaLabel: string; onValueChange: (v: string) => void;
    onSelect: (stock: { symbol: string; name: string }) => void;
}) => <><input id={p.id} aria-label={p.ariaLabel} value={p.value} onChange={e => p.onValueChange(e.target.value)} />
    <button type="button" onClick={() => p.onSelect({ symbol: 'MSFT', name: 'Microsoft' })}>Select Microsoft</button></> }));

const renderOptionTicket = (fetchOptionChain: (u: string) => Promise<unknown>) => {
    render(<LocaleProvider locale="en"><OrderTicket submitFill={vi.fn()} fetchOptionChain={fetchOptionChain as never} /></LocaleProvider>);
    fireEvent.click(screen.getByRole('button', { name: /option/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Select Microsoft' }));
};

describe('chain errors: cada razón dice su verdad, no una genérica', () => {
    it.each([
        ['invalidSymbol', /Enter a valid symbol/],
        ['notCovered', /no listed options in the free source/],
        ['saturated', /asks to wait a few seconds/],
        ['noAuth', /Sign in to query the chain/],
    ] as const)('razón %s pinta su mensaje y los campos manuales siguen', async (reason, message) => {
        const fetchOptionChain = vi.fn().mockResolvedValue({ ok: false, reason });
        renderOptionTicket(fetchOptionChain);
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /show real chain/i })); });
        expect(await screen.findByText(message)).toBeInTheDocument();
        // La degradación es honesta: el alta manual nunca desaparece.
        expect(screen.getByLabelText('Strike')).toBeInTheDocument();
    });
});

describe('clientOrderIdAfter: un fill nunca se duplica por reintento', () => {
    const gen = () => 'new-id';
    it('fallo de red o desconocido: conserva el id (reintento idempotente)', () => {
        expect(clientOrderIdAfter({ ok: false, error: 'offline' }, 'current-id', gen)).toBe('current-id');
    });
    it('duplicado de un fill persistido (sin reason): conserva el id', () => {
        expect(clientOrderIdAfter({ ok: true, outcome: 'duplicate', reason: null } as never, 'current-id', gen)).toBe('current-id');
    });
    it('rechazo persistido o fill nuevo: id nuevo para la siguiente orden', () => {
        expect(clientOrderIdAfter({ ok: true, outcome: 'duplicate', reason: 'already_filled' } as never, 'current-id', gen)).toBe('new-id');
        expect(clientOrderIdAfter({ ok: true, outcome: 'filled' } as never, 'current-id', gen)).toBe('new-id');
    });
});
