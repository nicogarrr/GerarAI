import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    getAlertBacklogSummary: vi.fn(), archiveAlertBacklog: vi.fn(),
    bulkSnoozeAutomaticRules: vi.fn(), bulkUnsnoozeAutomaticRules: vi.fn(),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
// Conteo de la bandeja pintada: fuente única de los contadores.
const openCount = { open: 2216, critical: 8, high: 59, medium: 900, low: 1200, info: 49 };
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/i18n/client', () => ({
    // Solo los contadores se interpolan para poder afirmarlos; el resto
    // de claves se queda como nombre accesible exacto.
    useT: () => (key: string, values?: Record<string, unknown>) =>
        values && (key === 'alerts.backlog.requiresAction' || key.startsWith('alerts.backlog.severityBreakdown'))
            ? `${key}:${Object.values(values).join('/')}`
            : key,
}));
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: toast }));

import { AlertBacklogPanel } from '@/components/alerts/AlertBacklogPanel';

// Forma completa de AlertBacklogSummary: sin bySeverity/openFacts el panel
// rompía al pintar y el test moría antes de probar la recuperación.
const initial = {
    openFacts: 0,
    bySeverity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    actionRequired: 0,
    requiresAction: false, groupedCopies: 0, acknowledgedFacts: 2, staleFacts: 0, archiveCandidates: 1, archiveMinAgeDays: 30,
    oldestOpenDays: 45,
    rules: { total: 3, mine: 0, automatic: 3, unknown: 0, automaticBulkSnoozed: 3 },
};

beforeEach(() => vi.resetAllMocks());

// El resumen vive plegado y su lectura solo se pide al desplegar: sin
// desplegar no hay petición compitiendo con la bandeja exacta.
function expand(container: HTMLElement) {
    const details = container.querySelector('details');
    if (!details) throw new Error('sin details de backlog');
    details.open = true;
    fireEvent(details, new Event('toggle', { bubbles: true }));
}

describe('recuperación de la lectura del backlog de Alertas', () => {
    it('IAW-08: el error inicial se ve con reintento, no desaparece en silencio', async () => {
        api.getAlertBacklogSummary
            .mockRejectedValueOnce(new Error('consulta temporal'))
            .mockResolvedValueOnce(initial);
        const { container } = render(<AlertBacklogPanel openCount={openCount} />);
        expect(api.getAlertBacklogSummary).not.toHaveBeenCalled();
        expand(container);
        expect(await screen.findByRole('alert')).toHaveTextContent('ui.system.failedDetail');
        fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
        // Al cargar, las reconocidas viajan fuera del conteo abierto.
        expect(await screen.findByText(/alerts\.backlog\.acknowledgedOther/)).toBeInTheDocument();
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
        const { container } = render(<AlertBacklogPanel openCount={openCount} onChanged={onChanged} />);
        expand(container);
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

    it('los contadores salen de la bandeja, no de la lectura del resumen', async () => {
        // El resumen llega de otra lectura y puede decir 68/2.217
        // mientras la bandeja ya pinta 67/2.216: la cabecera no puede
        // enseñar la cifra vieja junto a la del cuerpo.
        api.getAlertBacklogSummary.mockResolvedValueOnce({
            ...initial, openFacts: 2217, actionRequired: 68, requiresAction: true,
            bySeverity: { critical: 8, high: 60, medium: 900, low: 1200, info: 49 },
        });
        const { container } = render(<AlertBacklogPanel openCount={openCount} />);
        expand(container);
        expect(await screen.findByText(/alerts\.backlog\.requiresAction:67\/8\/59/)).toBeInTheDocument();
        expect(screen.getByText(/alerts\.backlog\.severityBreakdownOther:2216\//)).toBeInTheDocument();
        expect(document.body.textContent).not.toContain('2217');
        expect(document.body.textContent).not.toContain(':68/');
    });

    it('con 1 copia, 1 reconocido y 1 abierto elige las claves en singular', async () => {
        // Antes: «1 copias…», «hay 1 hechos» y «Quedan 1 hechos».
        api.getAlertBacklogSummary.mockResolvedValueOnce({
            ...initial, groupedCopies: 1, acknowledgedFacts: 1,
        });
        const { container } = render(<AlertBacklogPanel openCount={{ open: 1, critical: 1, high: 0, medium: 0, low: 0, info: 0 }} />);
        expand(container);
        expect(await screen.findByText(/alerts\.backlog\.groupedOne/)).toBeInTheDocument();
        expect(screen.getByText(/alerts\.backlog\.acknowledgedOne/)).toBeInTheDocument();
        expect(screen.getByText(/alerts\.backlog\.severityBreakdownOne:1\/1\/0\/0\/0\/0/)).toBeInTheDocument();
        expect(document.body.textContent).not.toMatch(/groupedOther|acknowledgedOther|severityBreakdownOther/);
    });
});
