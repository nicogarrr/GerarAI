import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';

const m = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), showError: vi.fn(), apply: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: m.error } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));
vi.mock('@/lib/actions/corporate-actions.actions', () => ({
    applyCorporateAction: m.apply,
    getCorporateActions: vi.fn(async () => []),
}));

import CorporateActionsView from '@/components/corporate-actions/CorporateActionsView';
import type { DataRecord } from '@/components/data/RecordViews';

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

const split = (extra: Record<string, unknown>): DataRecord => ({
    id: 7, ticker: 'ASTS', action_type: 'split', effective_date: '2026-10-01', ratio: 2, ...extra,
});

describe('CorporateActionsView (lote 42)', () => {
    it('dividendo declarado del proveedor: informativo; declarado=false: importe incierto', () => {
        render(<CorporateActionsView initialActions={[
            { id: 1, ticker: 'ASTS', action_type: 'dividend', effective_date: '2026-10-30', amount_per_share: 0.5, currency: 'USD', declared: true },
            { id: 2, ticker: 'SAN', action_type: 'dividend', effective_date: '2026-10-30', amount_per_share: 0.5, currency: 'EUR', declared: false },
        ]} />);
        expect(screen.getAllByText('Del proveedor').length).toBeGreaterThan(0);
        expect(screen.getAllByText('Importe incierto').length).toBeGreaterThan(0);
    });

    it('estado aplicado: por applied=true y por applied_at con fecha; boton solo si no aplicada', () => {
        render(<CorporateActionsView initialActions={[
            split({ id: 1, applied: true }),
            split({ id: 2, effective_date: '2026-09-01', applied: null, applied_at: '2026-10-02T10:00:00Z' }),
            split({ id: 3, effective_date: '2026-08-01', applied: false }),
        ]} />);
        // Las aplicadas no ofrecen accion: solo queda una fila accionable
        // (la vista pinta tabla de escritorio y tarjetas moviles, x2 botones).
        expect(screen.getAllByRole('button', { name: /Aplicar/ }).length).toBe(2);
    });

    it('split historico y sin posicion: badges sin boton de aplicar', () => {
        render(<CorporateActionsView initialActions={[
            split({ id: 1, historical: true }),
            split({ id: 2, effective_date: '2026-09-01', no_position: true }),
        ]} />);
        // Por defecto «solo mi cartera» oculta la sin posición y el
        // histórico ya reflejado va oculto: se revelan ambos.
        fireEvent.click(screen.getByLabelText(/Solo mi cartera/));
        fireEvent.click(screen.getByLabelText(/Mostrar histórico ya reflejado/));
        expect(screen.getAllByText('Histórico, ya reflejado').length).toBeGreaterThan(0);
        expect(screen.getAllByText('Sin posición: nada que ajustar').length).toBeGreaterThan(0);
        expect(screen.queryAllByRole('button', { name: /Aplicar/ }).length).toBe(0);
    });

    it('aplicar pinta la fila con la respuesta del backend y celebra', async () => {
        m.apply.mockResolvedValue(split({ id: 3, applied: true, applied_at: '2026-12-10T07:00:00Z' }));
        render(<CorporateActionsView initialActions={[split({ id: 3, applied: false })]} />);
        fireEvent.click(screen.getAllByRole('button', { name: /Aplicar/ })[0]);
        await waitFor(() => expect(m.apply).toHaveBeenCalledWith(3));
        await waitFor(() => expect(m.success).toHaveBeenCalled());
        // Pin no ambiguo del repintado (mata el mutante sin replace(appliedRecord)):
        // los botones «Aplicar» de ESA fila desaparecen tras aplicar.
        await waitFor(() => expect(screen.queryAllByRole('button', { name: /Aplicar/ })).toHaveLength(0));
    });

    it('un fallo al aplicar ofrece reintento que vuelve a llamar con el mismo id', async () => {
        m.apply.mockRejectedValueOnce(new Error('fetch failed')).mockResolvedValueOnce(split({ id: 3, applied: true }));
        render(<CorporateActionsView initialActions={[split({ id: 3, applied: false })]} />);
        fireEvent.click(screen.getAllByRole('button', { name: /Aplicar/ })[0]);
        await waitFor(() => expect(m.showError).toHaveBeenCalled());
        const options = m.showError.mock.calls[0][1] as { onRetry: () => Promise<void> };
        await options.onRetry();
        expect(m.apply).toHaveBeenCalledTimes(2);
        expect(m.apply).toHaveBeenNthCalledWith(2, 3);
    });

    it('un registro sin id numerico no puede aplicarse (boton deshabilitado)', () => {
        render(<CorporateActionsView initialActions={[split({ id: undefined, action_id: 'abc', applied: false })]} />);
        screen.getAllByRole('button', { name: /Aplicar/ }).forEach((b) => expect(b).toBeDisabled());
    });

    it('con ?ticker= solo se ven las acciones de esa empresa', () => {
        render(<CorporateActionsView ticker="ASTS" initialActions={[
            split({ id: 1, ticker: 'ASTS', applied: false }),
            split({ id: 2, ticker: 'SAN', applied: false }),
        ]} />);
        expect(screen.getAllByText('ASTS').length).toBeGreaterThan(0);
        expect(screen.queryByText('SAN')).toBeNull();
    });
});
