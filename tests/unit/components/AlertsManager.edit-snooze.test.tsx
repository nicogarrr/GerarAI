import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createCompoundAlertResult: vi.fn(),
    createAlertResult: vi.fn(), deleteAlert: vi.fn(), getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(), getRecentTriggeredAlerts: vi.fn(),
    updateAlert: vi.fn(), setAlertSnooze: vi.fn(), getAlertTickerQuote: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: api.getTelegramStatus }));
vi.mock('@/lib/alerts/delivery-channels-fetch', async () => ({
    fetchDeliveryChannels: vi.fn((await import('./alerts-price-channel')).fetchDeliveryChannels),
}));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({
    fetchAlertsOverview: async () => {
        const alerts = await import('@/lib/actions/alerts.actions');
        const telegram = await import('@/lib/actions/telegram.actions');
        const [result, telegramStatus, recent] = await Promise.all([
            alerts.getUserAlertsResult(),
            telegram.getTelegramStatus().catch(() => null),
            alerts.getRecentTriggeredAlerts(10).catch(() => []),
        ]);
        return { result, telegramStatus, recent };
    },
}));
vi.mock('@/lib/actions/research.actions', () => ({ reviewResearchExpectations: vi.fn() }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ id, value, onValueChange, ariaLabel }: { id: string; value: string; onValueChange: (value: string) => void; ariaLabel: string }) => (
        <input id={id} value={value} aria-label={ariaLabel} onChange={(event) => onValueChange(event.target.value)} />
    ),
}));

import { expandFirst, loadedRows, menuItem } from './alerts-menu';
import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';
import { LocaleProvider } from '@/lib/i18n/client';
import AlertsManager from '@/components/alerts/AlertsManager';
import CombinedAlertPanel from '@/components/alerts/CombinedAlertPanel';
import { showErrorToast } from '@/lib/toast';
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
    return (await loadedRows())[0];
}

describe('editar una regla', () => {
    it.each([
        ['thesis_invalidation', undefined],
        ['ma_cross', 'user'],
        ['combined', 'user'],
        ['price_above', 'thesis'],
        ['legacy', undefined],
    ])('no ofrece el editor simple para %s (%s), sin quitar el resto de acciones', async (kind, source) => {
        const row = baseAlert({ type: kind as Alert['type'], ruleType: kind, source });
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [row] });
        fireEvent.click(await load());
        const menu = within(screen.getByRole('menu'));
        expect(menu.queryByRole('menuitem', { name: /^Editar alerta:/ })).toBeNull();
        expect(menu.getByRole('menuitem', { name: 'Silenciar' })).toBeEnabled();
        expect(menu.getByRole('menuitem', { name: /^Eliminar alerta:/ })).toBeEnabled();
    });

    it('al crear un cruce, las reglas se actualizan sin desmontar la página; un alta fallida no las recarga', async () => {
        const added = baseAlert({ _id: '43', symbol: 'MSFT', type: 'ma_cross' as Alert['type'], ruleType: 'ma_cross',
            source: 'user', name: 'MSFT: cruce 20/50' });
        api.createCompoundAlertResult.mockResolvedValueOnce({ ok: false, message: 'No se pudo crear' })
            .mockResolvedValueOnce({ ok: true, alert: added });
        render(<><AlertsManager /><div data-testid="compound"><CombinedAlertPanel /></div></>);
        await loadedRows();
        const form = within(screen.getByTestId('compound'));
        fireEvent.change(form.getByLabelText('Símbolo'), { target: { value: 'MSFT' } });
        const create = form.getByRole('button', { name: 'Crear alerta' });
        fireEvent.click(create);
        expect(await form.findByText('No se pudo crear')).toBeVisible();
        expect(api.getUserAlertsResult).toHaveBeenCalledTimes(1);
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [baseAlert(), added] });
        fireEvent.click(create);
        expect(await screen.findByText(added.name!)).toBeVisible();
        expect(api.getUserAlertsResult).toHaveBeenCalledTimes(2);
        fireEvent.click(screen.getByRole('button', { name: 'Cruce de medias', pressed: false }));
        expect(screen.getByText(added.name!)).toBeVisible();
        expect(screen.queryByText('AAPL: Precio por encima de 150')).toBeNull();
    });

    beforeEach(() => {
        api.getTelegramStatus.mockResolvedValue({ configured: true });
    });

    async function save(dialog: HTMLElement) {
        const submit = within(dialog).getByRole('button', { name: 'Guardar' });
        await waitFor(() => expect(submit).toBeEnabled());
        fireEvent.click(submit);
    }

    it('abre el formulario con los valores actuales y guarda con PATCH', async () => {
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));

        const dialog = await screen.findByRole('dialog');
        expect(within(dialog).getByRole('textbox', { name: 'Símbolo' })).toHaveValue('AAPL');
        expect(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' })).toHaveValue('150');

        fireEvent.change(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' }), {
            target: { value: '175,5' },
        });
        await save(dialog);

        await waitFor(() => expect(api.updateAlert).toHaveBeenCalledWith('42', {
            symbol: 'AAPL',
            type: 'price_above',
            condition: { operator: '>', value: 175.5 },
            severity: 'medium',
        }));
        await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Alerta actualizada'));
        expect(api.getUserAlertsResult.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    it('el atajo -5% al editar una alerta «por encima de» la guarda como «por debajo de»', async () => {
        api.getAlertTickerQuote.mockResolvedValue({ symbol: 'AAPL', price: 200, currency: 'USD' });
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(await within(dialog).findByRole('button', { name: 'Fijar umbral -5% respecto al precio actual' }));
        await save(dialog);
        await waitFor(() => expect(api.updateAlert).toHaveBeenCalledWith('42', {
            symbol: 'AAPL',
            type: 'price_below',
            condition: { operator: '<', value: 190 },
            severity: 'medium',
        }));
    });

    it('no guarda un umbral inválido y avisa dentro del diálogo', async () => {
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByRole('textbox', { name: 'Precio (divisa de la cotización)' }), {
            target: { value: '0' },
        });
        await save(dialog);

        await waitFor(() => expect(toast.error).toHaveBeenCalledWith('El precio debe ser mayor que 0'));
        expect(api.updateAlert).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog')).toBeVisible();
    });

    it('cancelar cierra sin llamar al motor', async () => {
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(api.updateAlert).not.toHaveBeenCalled();
    });

    it('error del motor: aviso inline dentro del diálogo, que no se cierra', async () => {
        api.updateAlert.mockRejectedValue(new Error('El operador no coincide con el tipo'));
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));
        const dialog = await screen.findByRole('dialog');
        await save(dialog);

        // Inline y no toast: el toast caería bajo el modal.
        expect(await within(dialog).findByText('El operador no coincide con el tipo')).toBeInTheDocument();
        expect(screen.getByRole('dialog')).toBeVisible();
        expect(toast.success).not.toHaveBeenCalledWith('Alerta actualizada');
    });

    it('Escape cierra la edición y una reapertura no arrastra el error', async () => {
        api.updateAlert.mockRejectedValue(new Error('fallo del motor'));
        await load();
        fireEvent.click(await menuItem(/^Editar alerta:/));
        let dialog = await screen.findByRole('dialog');
        await save(dialog);
        expect(await within(dialog).findByText('fallo del motor')).toBeInTheDocument();

        fireEvent.keyDown(dialog, { key: 'Escape', code: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

        fireEvent.click(await menuItem(/^Editar alerta:/));
        dialog = await screen.findByRole('dialog');
        expect(within(dialog).queryByText('fallo del motor')).not.toBeInTheDocument();
    });
});

describe('silenciar y reactivar', () => {
    it('silencia hasta el final del día elegido y refresca la lista', async () => {
        await load();
        fireEvent.click(await menuItem('Silenciar'));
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

    it('una fecha pasada avisa y no llama al motor', async () => {
        await load();
        fireEvent.click(await menuItem('Silenciar'));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
            target: { value: '2020-01-01' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));

        await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Elige una fecha futura'));
        expect(api.setAlertSnooze).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog')).toBeVisible();
    });

    it('fallo al silenciar: toast de error y el diálogo sigue abierto', async () => {
        api.setAlertSnooze.mockRejectedValue(new Error('fallo de red'));
        await load();
        fireEvent.click(await menuItem('Silenciar'));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
            target: { value: '2099-01-31' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));

        await waitFor(() => expect(showErrorToast).toHaveBeenCalled());
        expect(screen.getByRole('dialog')).toBeVisible();
    });

    it('cancelar cierra el silencio sin llamar al motor, y Escape también', async () => {
        await load();
        fireEvent.click(await menuItem('Silenciar'));
        let dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

        fireEvent.click(await menuItem('Silenciar'));
        dialog = await screen.findByRole('dialog');
        fireEvent.keyDown(dialog, { key: 'Escape', code: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(api.setAlertSnooze).not.toHaveBeenCalled();
    });

    it('fallo al reactivar: toast de error y la regla sigue silenciada', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: '2099-01-31T22:59:59.000Z' })],
        });
        api.setAlertSnooze.mockRejectedValue(new Error('fallo de red'));
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        fireEvent.click(await menuItem('Reactivar'));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalled());
        expect(toast.success).not.toHaveBeenCalledWith('Alerta reactivada');
    });

    it('actualiza el estado al vencer el silencio sin recargar', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: new Date(Date.now() + 1500).toISOString() })],
        });
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        await waitFor(() => expect(screen.queryByText(/^Silenciada hasta/)).toBeNull(), { timeout: 3500 });
        expect(api.getUserAlertsResult).toHaveBeenCalledTimes(1);
    });

    it('una regla silenciada se anuncia y ofrece reactivar sin PATCH de fecha', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: '2099-01-31T22:59:59.000Z' })],
        });
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        fireEvent.click(await menuItem('Reactivar'));
        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledWith('42', null));
        await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Alerta reactivada'));
    });

    it.each(['same', 'date', 'rule'] as const)('Reintentar solo repite el silencio original (%s)', async (change) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true, alerts: [baseAlert(), baseAlert({ _id: '43', symbol: 'MSFT' })],
        });
        api.setAlertSnooze.mockRejectedValueOnce(new Error('Failed to fetch'));
        await load();
        fireEvent.click(await menuItem('Silenciar'));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
            target: { value: '2099-01-31' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry;
        expect(retry).toBeTypeOf('function');

        if (change === 'date') {
            fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
                target: { value: '2099-02-02' },
            });
        }
        if (change === 'rule') {
            fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
            const rows = await loadedRows();
            expect(rows).toHaveLength(2);
            fireEvent.click(rows[1]);
            fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Silenciar' }));
            fireEvent.change(within(await screen.findByRole('dialog')).getByLabelText('Silenciar hasta'), {
                target: { value: '2099-01-31' },
            });
        }
        await act(async () => { retry?.(); });
        expect(api.setAlertSnooze).toHaveBeenCalledTimes(change === 'same' ? 2 : 1);
        if (change === 'same') {
            expect(api.setAlertSnooze.mock.calls[1]).toEqual(api.setAlertSnooze.mock.calls[0]);
        }
    });

    it('Reintentar con un silencio en curso no duplica el PATCH', async () => {
        api.setAlertSnooze.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValue(new Promise(() => {}));
        await load();
        fireEvent.click(await menuItem('Silenciar'));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Silenciar hasta'), {
            target: { value: '2099-01-31' },
        });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));
        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(2));
        const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => Promise<void>;
        await retry();
        expect(api.setAlertSnooze).toHaveBeenCalledTimes(2);
    });

    it('fallo de red al reactivar: el Reintentar del toast repite la reactivación', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: '2099-01-31T22:59:59.000Z' })],
        });
        api.setAlertSnooze.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue(baseAlert());
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        fireEvent.click(await menuItem('Reactivar'));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => Promise<void>;
        await retry();

        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(2));
        expect(api.setAlertSnooze.mock.calls[1]).toEqual(['42', null]);
        await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Alerta reactivada'));
    });

    it('Reintentar de reactivar con una operación en curso no duplica el PATCH', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ snoozedUntil: '2099-01-31T22:59:59.000Z' })],
        });
        api.setAlertSnooze.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValue(new Promise(() => {}));
        render(<AlertsManager />);
        expect(await screen.findByText(/^Silenciada hasta/)).toBeVisible();
        fireEvent.click(await menuItem('Reactivar'));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        fireEvent.click(await menuItem('Reactivar'));
        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(2));
        const retry = vi.mocked(showErrorToast).mock.calls[0][1]?.onRetry as () => Promise<void>;
        await retry();
        expect(api.setAlertSnooze).toHaveBeenCalledTimes(2);
    });
});

describe('precio evaluado y distancia al umbral', () => {
    it('muestra el último cierre, su fecha y la distancia', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({
                lastValue: '160', lastCloseDate: '2026-11-28',
                lastEvaluatedAt: '2026-11-28T21:05:00Z', lastResultStatus: 'evaluated',
            })],
        });
        render(<AlertsManager />);
        await expandFirst();
        const line = await screen.findByText(/^Precio evaluado:/);
        expect(line).toHaveTextContent('Precio evaluado: 160');
        expect(line).toHaveTextContent('cierre del 28 nov 2026');
        // Movimiento necesario desde 160 hasta 150: 10/160, no 10/150.
        expect(line).toHaveTextContent('distancia al umbral: 6,3 %');
    });

    it.each([
        { locale: 'es', label: 'Variación evaluada: 7 %', distance: 'distancia en puntos porcentuales: 2' },
        { locale: 'en', label: 'Evaluated change: 7%', distance: 'distance in percentage points: 2' },
    ] as const)('la variación es un porcentaje y la distancia son puntos, no un cociente (%s)', async ({ locale, label, distance }) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ type: 'price_change', condition: { operator: '>', value: 5 }, lastValue: '7' })],
        });
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        fireEvent.click(await screen.findByRole('button', { name: locale === 'es' ? /^Ver detalle de / : /^Show details of / }));
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent(locale === 'es' ? 'Variación superior al 5 %' : 'Price change above 5%');
        expect(row).toHaveTextContent(label);
        expect(row).toHaveTextContent(distance);
        expect(row).not.toHaveTextContent(/Precio actual:|Current price:|2\s*%/);
    });

    it.each([
        { locale: 'es', threshold: '0,0011', observed: 'Precio evaluado: 0,000012' },
        { locale: 'en', threshold: '0.0011', observed: 'Evaluated price: 0.000012' },
    ] as const)('un umbral o cierre positivo no se redondea a cero (%s)', async ({ locale, threshold, observed }) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ type: 'price_below', condition: { operator: '<', value: '0.0011' }, lastValue: '0.000012' })],
        });
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        const button = await screen.findByRole('button', { name: locale === 'es' ? /^Ver detalle de / : /^Show details of / });
        expect(button).toHaveTextContent(threshold);
        fireEvent.click(button);
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent(observed);
        expect(row).not.toHaveTextContent(/[$€£]|USD/);
    });

    it.each([
        { locale: 'es', rounded: '≈3,1959', exact: '3,1959' },
        { locale: 'en', rounded: '≈3.1959', exact: '3.1959' },
    ] as const)('marca solo el umbral redondeado y no pierde la precisión guardada (%s)', async ({ locale, rounded, exact }) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [
                baseAlert({ symbol: 'MSFT', condition: { operator: '>', value: '3.1959000000000000001' } }),
                baseAlert({ _id: '43', symbol: 'AAPL', condition: { operator: '>', value: '3.1959' } }),
            ],
        });
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        const approximate = await screen.findByText(/^MSFT:/);
        const precise = screen.getByText(/^AAPL:/);
        expect(approximate).toHaveTextContent(rounded);
        expect(precise).toHaveTextContent(exact);
        expect(precise).not.toHaveTextContent('≈');
    });

    it.each([
        { locale: 'es', near: 'distancia al umbral: 0,01 %', at: 'distancia al umbral: 0,0 %' },
        { locale: 'en', near: 'distance to threshold: 0.01%', at: 'distance to threshold: 0.0%' },
    ] as const)('distingue un cierre próximo al umbral de una coincidencia exacta (%s)', async ({ locale, near, at }) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [
                baseAlert({ symbol: 'MSFT', condition: { operator: '>', value: 100 }, lastValue: '100.01' }),
                baseAlert({ _id: '43', symbol: 'AAPL', condition: { operator: '>', value: 100 }, lastValue: '100' }),
            ],
        });
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        const rows = await screen.findAllByTestId('alert-row');
        expect(rows).toHaveLength(2);
        for (const row of rows) {
            fireEvent.click(within(row).getByRole('button', { name: locale === 'es' ? /^Ver detalle de / : /^Show details of / }));
            expect(row).toHaveTextContent(row.textContent?.includes('MSFT') ? near : at);
        }
    });

    it('un cierre en blanco no equivale a una cotización de cero', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [baseAlert({ lastValue: '   ' })] });
        render(<AlertsManager />);
        await expandFirst();
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent('Precio evaluado: N/D');
        expect(row).toHaveTextContent('distancia al umbral: N/D');
    });

    it('umbral 0 y cierre válido: la distancia a cero es 100 % del precio evaluado', async () => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ condition: { operator: '>', value: 0 }, lastValue: '160' })],
        });
        render(<AlertsManager />);
        await expandFirst();
        const line = await screen.findByText(/^Precio evaluado:/);
        expect(line).toHaveTextContent('Precio evaluado: 160');
        expect(line).toHaveTextContent('distancia al umbral: 100,0 %');
        expect(line.textContent).not.toMatch(/Infinity|NaN|∞/);
    });

    it('cierre evaluado 0: distancia N/D, nunca divide entre cero', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [baseAlert({ lastValue: '0' })] });
        render(<AlertsManager />);
        await expandFirst();
        const line = await screen.findByText(/^Precio evaluado:/);
        expect(line).toHaveTextContent('Precio evaluado: N/D');
        expect(line).toHaveTextContent('distancia al umbral: N/D');
        expect(line.textContent).not.toMatch(/Infinity|NaN|∞/);
    });

    it('sin cierre evaluado escribe N/D, nunca un precio inventado', async () => {
        await load();
        await expandFirst();
        const line = screen.getByText(/^Precio evaluado:/);
        expect(line).toHaveTextContent('Precio evaluado: N/D');
        expect(line).toHaveTextContent('distancia al umbral: N/D');
    });

    it.each(['news', 'earnings'] as const)('los eventos (%s) no enseñan un precio ni una distancia inventados', async (type) => {
        api.getUserAlertsResult.mockResolvedValue({
            ok: true,
            alerts: [baseAlert({ type, condition: { operator: '>', value: 0 }, lastValue: '1' })],
        });
        render(<AlertsManager />);
        await expandFirst();
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent('Creada:');
        expect(row).not.toHaveTextContent(/Precio actual:|Precio evaluado:|Variación evaluada:|distancia al umbral:|N\/D/);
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
        await expandFirst();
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
        await expandFirst();
        expect(await screen.findByText(/el último cierre guardado es antiguo; se evaluará con el cierre de hoy/)).toBeVisible();
    });
});

describe('canales reales con lectura parcial', () => {
    beforeEach(() => {
        // No conocemos los permisos: el aviso remite al panel de canales.
        vi.mocked(fetchDeliveryChannels).mockResolvedValueOnce({
            telegramSubs: null, emailStatus: null, pushStatus: null,
        });
    });

    it('no promete entrega si falta el resto de canales y Telegram no está configurado', async () => {
        api.getTelegramStatus.mockResolvedValueOnce({ configured: false });
        await load();
        await waitFor(() => expect(vi.mocked(fetchDeliveryChannels)).toHaveBeenCalled());
        // Contrato vigente: sin canal activo ni acción realizable el aviso
        // no se pinta; no se afirma ni entrega ni «no se pudo comprobar».
        expect(screen.queryByTestId('alerts-channels-once')).not.toBeInTheDocument();
        expect(screen.queryByText(/Canales: En la app/)).not.toBeInTheDocument();
        expect(screen.queryByText(/no se pudo comprobar este aviso/)).not.toBeInTheDocument();
    });

    it('Telegram configurado en el servidor tampoco confirma la entrega sin leer las preferencias', async () => {
        api.getTelegramStatus.mockResolvedValue({
            enabled: true, has_bot_token: true, has_chat_id: true, configured: true,
        });
        await load();
        await waitFor(() => expect(vi.mocked(fetchDeliveryChannels)).toHaveBeenCalled());
        // Sin la lectura de suscripciones Telegram queda «sin comprobar» y
        // un canal sin comprobar no se anuncia: el aviso no se pinta.
        expect(screen.queryByTestId('alerts-channels-once')).not.toBeInTheDocument();
        expect(screen.queryByText(/Canales: En la app/)).not.toBeInTheDocument();
        expect(screen.queryByText(/no se pudo comprobar este aviso/)).not.toBeInTheDocument();
    });
});
