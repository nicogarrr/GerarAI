import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/corporate-actions.actions', () => ({
    applyCorporateAction: vi.fn(),
    getCorporateActions: vi.fn(async () => []),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import CorporateActionsView from '@/components/corporate-actions/CorporateActionsView';
import type { DataRecord } from '@/components/data/RecordViews';

const dividend = (id: number, source: string): DataRecord => ({
    id,
    ticker: 'ASTS',
    action_type: 'dividend',
    amount_per_share: 0.5,
    currency: 'USD',
    pay_date: '2026-11-15',
    effective_date: '2026-10-30',
    source,
    declared: true,
});

describe('CorporateActionsView', () => {
    it('no pinta el proveedor en crudo; conserva el matiz de ajuste por splits', () => {
        render(<CorporateActionsView initialActions={[dividend(1, 'yahoo_finance')]} />);
        expect(document.body.textContent).not.toContain('yahoo_finance');
        expect(document.body.textContent).not.toContain('fuente');
        expect(screen.getAllByText(/ajustado por splits/).length).toBeGreaterThan(0);
    });
    it('por defecto solo mi cartera: oculta los ajenos (no_position) y el filtro los revela', () => {
        const mine = { id: 1, ticker: 'MINE', action_type: 'split', effective_date: '2026-10-01', ratio: 2, no_position: false };
        const foreign = { id: 2, ticker: 'AJENA', action_type: 'split', effective_date: '2026-10-01', ratio: 2, no_position: true };
        render(<CorporateActionsView initialActions={[mine, foreign]} />);
        expect(screen.getAllByText('MINE').length).toBeGreaterThan(0);
        expect(screen.queryByText('AJENA')).not.toBeInTheDocument();
        expect(screen.getByText(/1 visibles · 1 ocultos · 2 en total/)).toBeInTheDocument();
        fireEvent.click(screen.getByLabelText(/Solo mi cartera/));
        expect(screen.getAllByText('AJENA').length).toBeGreaterThan(0);
        fireEvent.click(screen.getByLabelText(/Solo mi cartera/));
        expect(screen.queryByText('AJENA')).not.toBeInTheDocument();
    });
    it('vacío de cartera con ajenos ocultos: lo dice y cuenta los ocultos', () => {
        const foreign = { id: 2, ticker: 'AJENA', action_type: 'split', effective_date: '2026-10-01', ratio: 2, no_position: true };
        render(<CorporateActionsView initialActions={[foreign]} />);
        expect(screen.getByText(/Sin eventos de tu cartera\. Hay 1 fuera de tu cartera/)).toBeInTheDocument();
        expect(screen.queryByText('AJENA')).not.toBeInTheDocument();
    });
    it('posición cerrada (in_portfolio=false, con libro) no es cartera: oculta y conteos cuadran', () => {
        const mine = { id: 1, ticker: 'MINE', action_type: 'split', effective_date: '2026-10-01', ratio: 2, no_position: false, in_portfolio: true };
        const closed = { id: 2, ticker: 'CERRADA', action_type: 'split', effective_date: '2026-11-01', ratio: 2, no_position: false, in_portfolio: false };
        render(<CorporateActionsView initialActions={[mine, closed]} />);
        expect(screen.queryByText('CERRADA')).not.toBeInTheDocument();
        expect(screen.getByText(/1 visibles · 1 ocultos · 2 en total/)).toBeInTheDocument();
        fireEvent.click(screen.getByLabelText(/Solo mi cartera/));
        expect(screen.getAllByText('CERRADA').length).toBeGreaterThan(0);
        expect(screen.getByText(/2 visibles · 0 ocultos · 2 en total/)).toBeInTheDocument();
    });
    it('ordena por fecha de efecto descendente aunque el dividendo llegue al final', () => {
        const oldSplit = { id: 1, ticker: 'VIEJA', action_type: 'split', effective_date: '2026-01-01', ratio: 2, in_portfolio: true };
        const newDiv = { id: 2, ticker: 'NUEVA', action_type: 'dividend', effective_date: '2026-12-01', amount_per_share: 1, currency: 'USD', declared: true, in_portfolio: true };
        render(<CorporateActionsView initialActions={[oldSplit, newDiv]} />);
        const text = document.body.textContent ?? '';
        expect(text.indexOf('NUEVA')).toBeLessThan(text.indexOf('VIEJA'));
    });
    it('pagina la lista (25 eventos por página)', () => {
        const many = Array.from({ length: 30 }, (_, i) => ({ id: i + 1, ticker: `T${i + 1}`, action_type: 'split', effective_date: '2026-10-01', ratio: 2 }));
        render(<CorporateActionsView initialActions={many} />);
        expect(screen.getAllByRole('navigation', { name: 'Paginación de eventos' }).length).toBe(2);
        expect(screen.queryByText('T26')).not.toBeInTheDocument();
    });
});
