import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    getAlertBacklogSummary: vi.fn(), archiveAlertBacklog: vi.fn(),
    bulkSnoozeAutomaticRules: vi.fn(), bulkUnsnoozeAutomaticRules: vi.fn(),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: toast }));

import { AlertBacklogPanel } from '@/components/alerts/AlertBacklogPanel';

// Forma completa de AlertBacklogSummary: sin bySeverity/openFacts el panel
// rompía al pintar y el test moría antes de probar la recuperación.
const initial = {
    openFacts: 0,
    bySeverity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    actionRequired: 0,
    requiresAction: false, groupedCopies: 0, acknowledgedFacts: 2, archiveCandidates: 1, archiveMinAgeDays: 30,
    oldestOpenDays: 45,
    rules: { total: 3, mine: 0, automatic: 3, unknown: 0, automaticBulkSnoozed: 3 },
};

beforeEach(() => vi.resetAllMocks());

describe('recuperación de la lectura del backlog de Alertas', () => {
    it('IAW-08: el error inicial se ve con reintento, no desaparece en silencio', async () => {
        api.getAlertBacklogSummary
            .mockRejectedValueOnce(new Error('consulta temporal'))
            .mockResolvedValueOnce(initial);
        render(<AlertBacklogPanel />);
        expect(await screen.findByRole('alert')).toHaveTextContent('ui.system.failedDetail');
        fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
        // Al cargar, las reconocidas viajan fuera del conteo abierto.
        expect(await screen.findByText(/alerts\.backlog\.acknowledged/)).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('si se guardó pero falló la lectura, reintenta solo la lectura y no ofrece acciones con cifras antiguas', async () => {
        const onChanged = vi.fn();
        api.bulkUnsnoozeAutomaticRules.mockResolvedValueOnce({ restored: 3 });
        const final = { ...initial, archiveCandidates: 0, rules: { ...initial.rules, automaticBulkSnoozed: 0 } };
        let finishReload: (value: typeof final) => void = () => { throw new Error('no hay lectura pendiente'); };
        api.getAlertBacklogSummary
            .mockResolvedValueOnce(initial)
            .mockRejectedValueOnce(new Error('consulta temporal'))
            .mockImplementationOnce(() => new Promise<typeof final>((resolve) => { finishReload = resolve; }));
        render(<AlertBacklogPanel onChanged={onChanged} />);
        fireEvent.click(await screen.findByRole('button', { name: 'alerts.backlog.resumeAutomatic' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('ui.system.failedDetail');
        expect(toast.success).toHaveBeenCalledOnce();
        expect(toast.error).not.toHaveBeenCalled();
        expect(onChanged).toHaveBeenCalledOnce();
        expect(screen.queryByRole('button', { name: 'alerts.backlog.resumeAutomatic' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'alerts.backlog.archiveButton' })).not.toBeInTheDocument();
        const retry = screen.getByRole('button', { name: 'common.actions.retry' });
        fireEvent.click(retry);
        expect(retry).toBeDisabled();
        fireEvent.click(retry);
        expect(api.getAlertBacklogSummary).toHaveBeenCalledTimes(3);
        finishReload(final);
        expect(await screen.findByRole('button', { name: 'alerts.backlog.pauseAutomatic' })).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(api.bulkUnsnoozeAutomaticRules).toHaveBeenCalledOnce();
        expect(api.archiveAlertBacklog).not.toHaveBeenCalled();
        expect(api.bulkSnoozeAutomaticRules).not.toHaveBeenCalled();
    });
});
