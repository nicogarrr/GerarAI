/**
 * TwrRebuildSection (A12, nuevas APIs): con historial insuficiente el
 * tearsheet ofrece reconstruir la serie TWR. Primero el plan (dry-run,
 * no escribe) y solo con el plan verificado, aplicar. El plan no
 * verificado y el fallo de red se declaran con su motivo y reintento;
 * nunca se pinta una reconstrucción como hecha sin el `applied` del
 * backend.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const { translate } = vi.hoisted(() => ({
    translate: (key: string, params?: Record<string, unknown>) =>
        params ? `${key} ${JSON.stringify(params)}` : key,
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => translate,
    useFormat: () => ({
        formatNumber: (v: number | null) => `N(${v})`,
        formatPercent: (v: number | null) => `P(${v})`,
        formatDate: (d: string) => `D(${d})`,
    }),
}));

const { getTwrRebuildPlan, applyTwrRebuild } = vi.hoisted(() => ({
    getTwrRebuildPlan: vi.fn(),
    applyTwrRebuild: vi.fn(),
}));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    getTwrRebuildPlan,
    applyTwrRebuild,
}));

import TwrRebuildSection from '@/components/portfolio/TwrRebuildSection';

const okPlan = {
    status: 'ok',
    range: { first: '2026-01-02', last: '2026-12-10' },
    existing_snapshots_in_range: 80,
    rows_to_insert: 79,
    returns_linked: 78,
};

describe('TwrRebuildSection', () => {
    it('muestra el plan verificado y aplica la reconstrucción', async () => {
        getTwrRebuildPlan.mockResolvedValueOnce(okPlan);
        applyTwrRebuild.mockResolvedValueOnce({
            ...okPlan,
            applied: true,
            inserted_snapshots: 79,
            deleted_snapshots: 80,
        });
        render(<TwrRebuildSection userId="user-1" />);

        expect(screen.getByText('portfolio.tearsheetExtra.rebuildTitle')).toBeInTheDocument();
        fireEvent.click(screen.getByText('portfolio.tearsheetExtra.rebuildPlanButton'));

        await waitFor(() =>
            expect(screen.getByText('portfolio.tearsheetExtra.rebuildApplyButton')).toBeInTheDocument(),
        );
        expect(screen.getByText(/rebuildRange/)).toBeInTheDocument();
        expect(getTwrRebuildPlan).toHaveBeenCalledWith('user-1');

        fireEvent.click(screen.getByText('portfolio.tearsheetExtra.rebuildApplyButton'));
        await waitFor(() =>
            expect(screen.getByText(/portfolio.tearsheetExtra.rebuildApplied/)).toBeInTheDocument(),
        );
        expect(screen.getByText('portfolio.tearsheetExtra.rebuildReload')).toBeInTheDocument();
    });

    it('con plan no verificado muestra el motivo y reintento, sin aplicar', async () => {
        getTwrRebuildPlan.mockResolvedValueOnce({
            status: 'no_transactions',
            reason: 'reconstruction_not_verified: se requiere status \'ok\'',
        });
        render(<TwrRebuildSection userId="user-1" />);

        fireEvent.click(screen.getByText('portfolio.tearsheetExtra.rebuildPlanButton'));
        await waitFor(() =>
            expect(screen.getByText(/portfolio.tearsheetExtra.rebuildNotVerified/)).toBeInTheDocument(),
        );
        // El motivo crudo del backend trae códigos internos: no se pinta.
        expect(screen.queryByText(/reconstruction_not_verified/)).not.toBeInTheDocument();
        expect(screen.queryByText('portfolio.tearsheetExtra.rebuildApplyButton')).not.toBeInTheDocument();
        expect(applyTwrRebuild).not.toHaveBeenCalled();
    });

    it('con fallo de red muestra error con reintento', async () => {
        getTwrRebuildPlan.mockRejectedValueOnce(new Error('boom'));
        render(<TwrRebuildSection userId="user-1" />);

        fireEvent.click(screen.getByText('portfolio.tearsheetExtra.rebuildPlanButton'));
        await waitFor(() =>
            expect(screen.getByText('portfolio.tearsheetExtra.rebuildError')).toBeInTheDocument(),
        );
        expect(screen.getByText('portfolio.tearsheetExtra.rebuildRetry')).toBeInTheDocument();
    });
});
