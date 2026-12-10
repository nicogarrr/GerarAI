import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    refresh: vi.fn(),
    del: vi.fn(async () => ({ ok: true })),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh }) }));
vi.mock('@/lib/actions/plan.actions', () => ({ deletePlanContribution: m.del }));

import DeleteContributionButton from '@/components/plan/DeleteContributionButton';

beforeEach(() => {
    vi.clearAllMocks();
    m.del.mockImplementation(async () => ({ ok: true }));
});
afterEach(cleanup);

const openConfirm = () => {
    render(<DeleteContributionButton contributionId={7} label="Aportación de enero" />);
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar aportación: Aportación de enero' }));
};

describe('DeleteContributionButton (lote 50)', () => {
    it('pide confirmacion con el nombre de la aportacion y lo que NO toca', () => {
        openConfirm();
        expect(screen.getByText('¿Eliminar la aportación Aportación de enero?')).toBeTruthy();
        expect(screen.getByText(/No toca tu cartera ni tus movimientos/)).toBeTruthy();
        expect(m.del).not.toHaveBeenCalled();
    });

    it('confirmar borra por id y refresca; el boton queda idle', async () => {
        openConfirm();
        fireEvent.click(screen.getByRole('button', { name: /^(Confirmar|Eliminar)$/ }));
        await waitFor(() => expect(m.del).toHaveBeenCalledWith(7));
        await waitFor(() => expect(m.refresh).toHaveBeenCalled());
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('un fallo del backend muestra el aviso y NO refresca', async () => {
        m.del.mockImplementation(async () => ({ ok: false }));
        openConfirm();
        fireEvent.click(screen.getByRole('button', { name: /^(Confirmar|Eliminar)$/ }));
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(screen.getByRole('alert').textContent).toBe('No se pudo eliminar. Inténtalo de nuevo.');
        expect(m.refresh).not.toHaveBeenCalled();
    });
});
