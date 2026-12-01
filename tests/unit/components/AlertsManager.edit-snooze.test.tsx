import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createAlertResult: vi.fn(), deleteAlert: vi.fn(), getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(), getRecentTriggeredAlerts: vi.fn(),
    updateAlert: vi.fn(), setAlertSnooze: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: api.getTelegramStatus }));
vi.mock('@/lib/actions/research.actions', () => ({ reviewResearchExpectations: vi.fn() }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ id, value, onValueChange, ariaLabel }: { id: string; value: string; onValueChange: (value: string) => void; ariaLabel: string }) => (
        <input id={id} value={value} aria-label={ariaLabel} onChange={(event) => onValueChange(event.target.value)} />
    ),
}));

import AlertsManager from '@/components/alerts/AlertsManager';
import { toast } from 'sonner';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

const baseAlert = (overrides: Partial<Alert> = {}): Alert => ({
    _id: '42', symbol: 'AAPL', type: 'price_above', condition: { operator: '>', value: 150 },
    isActive: true, createdAt: '2026-10-01T12:00:00Z', updatedAt: '2026-10-01T12:00:00Z',
    channels: ['in_app'], triggerCount: 0, ...overrides,
});

beforeEach(() => {
    vi.clearAllMocks();
    api.getUserAlertsResult.mockReset().mockResolvedValue({ ok: true, alerts: [baseAlert()] });
    api.getTelegramStatus.mockReset().mockResolvedValue(null);
    api.getRecentTriggeredAlerts.mockReset().mockResolvedValue([] as TriggeredAlertDelivery[]);
    api.updateAlert.mockReset().mockResolvedValue(baseAlert());
    api.setAlertSnooze.mockReset().mockResolvedValue(baseAlert());
});

async function load() {
    render(<AlertsManager />);
    return screen.findByRole('button', { name: /^Editar alerta:/ });
}

describe('editar una regla', () => {
    it('abre el formulario con los valores actuales y guarda con PATCH', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: /^Editar alerta:/ }));

        const dialog = await screen.findByRole('dialog');
        expect(within(dialog).getByRole('textbox', { name: 'Símbolo' })).toHaveValue('AAPL');
        expect(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' })).toHaveValue('150');

        fireEvent.change(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' }), {
            target: { value: '175,5' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }));

        await waitFor(() => expect(api.updateAlert).toHaveBeenCalledWith('42', {
            symbol: 'AAPL',
            type: 'price_above',
            condition: { operator: '>', value: 175.5 },
        }));
        await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Alerta actualizada'));
        expect(api.getUserAlertsResult.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    it('no guarda un umbral inválido y avisa dentro del diálogo', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: /^Editar alerta:/ }));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' }), {
            target: { value: '0' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }));

        await waitFor(() => expect(toast.error).toHaveBeenCalledWith('El precio debe ser mayor que 0'));
        expect(api.updateAlert).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog')).toBeVisible();
    });

    it('cancelar cierra sin llamar al motor', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: /^Editar alerta:/ }));
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(api.updateAlert).not.toHaveBeenCalled();
    });
});

describe('silenciar y reactivar', () => {
    it('silencia hasta el final del día elegido y refresca la lista', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: 'Silenciar' }));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
            target: { value: '2099-01-31' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));

        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(1));
        const [alertId, until] = api.setAlertSnooze.mock.calls[0] as [string, string];
        expect(alertId).toBe('42');
        // El silencio dura hasta el último minuto del día LOCAL elegido.
        const parsed = new Date(until);
        expect(parsed.getFullYear()).toBe(2099);
        expect(parsed.getMonth()).toBe(0);
        expect(parsed.getDate()).toBe(31);
        expect(parsed.getHours()).toBe(23);
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(api.getUserAlertsResult.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    it('una regla silenciada se anuncia y ofrece reactivar sin PATCH de fecha', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: '2099-01-31T22:59:59.000Z' })],
        });
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Reactivar' }));
        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledWith('42', null));
        await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Alerta reactivada'));
    });
});

describe('precio actual y distancia al umbral', () => {
    it('muestra el último cierre, su fecha y la distancia', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({
                lastValue: '160', lastCloseDate: '2026-11-28',
                lastEvaluatedAt: '2026-11-28T21:05:00Z', lastResultStatus: 'evaluated',
            })],
        });
        render(<AlertsManager />);
        const line = await screen.findByText(/^Precio actual:/);
        expect(line).toHaveTextContent('Precio actual: 160');
        expect(line).toHaveTextContent('cierre de 28 nov 2026');
        expect(line).toHaveTextContent('distancia al umbral: 6,7');
    });

    it('sin cierre evaluado escribe N/D, nunca un precio inventado', async () => {
        await load();
        const line = screen.getByText(/^Precio actual:/);
        expect(line).toHaveTextContent('Precio actual: N/D');
        expect(line).toHaveTextContent('distancia al umbral: N/D');
    });

    it('una noticia no tiene precio ni distancia: N/D', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ type: 'news', condition: { operator: '>', value: 0 }, lastValue: '1' })],
        });
        render(<AlertsManager />);
        const line = await screen.findByText(/^Precio actual:/);
        expect(line).toHaveTextContent('Precio actual: N/D');
        expect(line).toHaveTextContent('distancia al umbral: N/D');
    });
});

describe('copy de staleness', () => {
    it('fecha el último cierre y dice con cuál se evaluará', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({
                lastValue: '160', lastCloseDate: '2026-11-20',
                lastEvaluatedAt: '2026-11-28T21:05:00Z', lastResultStatus: 'skipped_stale_observation',
            })],
        });
        render(<AlertsManager />);
        expect(await screen.findByText(/último cierre 20 nov 2026; se evaluará con el cierre de hoy/)).toBeVisible();
    });

    it('sin fecha del cierre no inventa una: declara que el cierre guardado es antiguo', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({
                lastEvaluatedAt: '2026-11-28T21:05:00Z', lastResultStatus: 'skipped_stale_observation',
            })],
        });
        render(<AlertsManager />);
        expect(await screen.findByText(/el último cierre guardado es antiguo; se evaluará con el cierre de hoy/)).toBeVisible();
    });
});

describe('canales reales', () => {
    it('nombra la app como canal y enlaza Ajustes sin prometer Telegram sin configurar', async () => {
        await load();
        expect(screen.getByText('Canales: en la app')).toBeVisible();
        const settings = screen.getByRole('link', { name: 'Telegram sin configurar' });
        expect(settings).toHaveAttribute('href', '/settings#telegram');
        expect(screen.getByRole('link', { name: /^correo y push/ })).toHaveAttribute('href', '#alertas-email');
    });

    it('con Telegram configurado lo dice sin afirmar que esta regla lo entregue', async () => {
        api.getTelegramStatus.mockResolvedValue({
            enabled: true, has_bot_token: true, has_chat_id: true, configured: true,
        });
        await load();
        const link = screen.getByRole('link', { name: 'Telegram configurado en el servidor' });
        expect(link).toHaveAttribute('href', '/settings#telegram');
    });
});
