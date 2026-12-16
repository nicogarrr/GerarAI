import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: vi.fn(async () => null) }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import type { LiveMarketsResult, LiveQuote } from '@/lib/market/live-quotes';

const base: LiveQuote = {
    symbol: 'SHEL.L', nameKey: 'shell', kind: 'accion', unit: 'GBp', decimals: 2,
    price: 3820.5, change: 1, changePercent: 0.5, timestamp: 1_762_000_000, currency: 'GBp',
    session: 'regular', exchangeName: null, instrumentType: null,
};
// Foto fresca: la antigua (2025-11) la descartaba el panel y la fila no
// llegaba a pintarse tras el cambio de pestaña.
const result = (q: LiveQuote): LiveMarketsResult => ({ fetchedAt: Date.now(), groups: [{ key: 'accion', quotes: [q] }] });

describe('precio en peniques (GBp)', () => {
    it('se pinta como decimal con sufijo p, nunca como GBP (error 100x)', async () => {
        const { container } = render(<LiveMarketsPanel initial={result(base)} />);
        fireEvent.mouseDown(screen.getByRole('tab', { name: 'Acciones Europa' }));
        fireEvent.click(screen.getByRole('tab', { name: 'Acciones Europa' }));
        // Unidad GBp y escala: peniques tal cual (3820,50 p = 38,205 GBP);
        // nunca la cifra en libras ni el código de divisa.
        expect(await screen.findByText('3.820,50 p')).toBeInTheDocument();
        expect(container.textContent).not.toContain('GBP');
        expect(container.textContent).not.toContain('38,21');
    });
});
