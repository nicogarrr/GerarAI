import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createAlertResult: vi.fn(), deleteAlert: vi.fn(), getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(), getRecentTriggeredAlerts: vi.fn(),
    getAlertBacklogSummary: vi.fn(), archiveAlertBacklog: vi.fn(), getAlertTickerQuote: vi.fn(),
    bulkSnoozeAutomaticRules: vi.fn(), bulkUnsnoozeAutomaticRules: vi.fn(),
}));
const state = vi.hoisted(() => ({ query: '' }));

// Forma completa de AlertBacklogSummary: el panel de backlog se monta dentro
// del gestor y sin openFacts/bySeverity rompía el árbol entero de la prueba.
const backlogEmpty = {
    openFacts: 0,
    bySeverity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    actionRequired: 0, requiresAction: false, groupedCopies: 0, acknowledgedFacts: 0,
    staleFacts: 0, archiveCandidates: 0, archiveMinAgeDays: 30, oldestOpenDays: null,
    rules: { total: 0, mine: 0, automatic: 0, unknown: 0, automaticBulkSnoozed: 0 },
};
const { showErrorToast } = vi.hoisted(() => ({ showErrorToast: vi.fn() }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(state.query) }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: api.getTelegramStatus }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => import('./alerts-price-channel'));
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
vi.mock('@/lib/toast', () => ({ showErrorToast }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ id, value, onValueChange, onSelect, ariaLabel }: { id: string; value: string; onValueChange: (value: string) => void; onSelect: (stock: { symbol: string }) => void; ariaLabel: string }) => (
        <><input id={id} value={value} aria-label={ariaLabel} onChange={(event) => onValueChange(event.target.value)} /><button type="button" onClick={() => onSelect({ symbol: 'msft' })}>Seleccionar ticker sintético</button></>
    ),
}));
vi.mock('@/components/research/ExternalNewsHeadline', () => ({
    ExternalNewsHeadline: ({ headline, url }: { headline: string; url?: string | null }) => <a href={url ?? undefined}>{headline}</a>,
}));

import { expandFirst, loadedRows, menuItem } from './alerts-menu';
import AlertsManager from '@/components/alerts/AlertsManager';
import { AppError } from '@/lib/types/errors';
import { toast } from 'sonner';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

const alert: Alert = {
    _id: '42', symbol: 'AAPL', type: 'price_above', condition: { operator: '>', value: 150 },
    isActive: true, createdAt: '2026-10-01T12:00:00Z', updatedAt: '2026-10-01T12:00:00Z',
    channels: ['in_app'], triggerCount: 0,
};
const delivery = (overrides: Partial<TriggeredAlertDelivery> = {}): TriggeredAlertDelivery => ({
    id: 1, title: 'Aviso sintético', message: 'Detalle de prueba', severity: 'info', status: 'active',
    alert_type: 'price_above', channels: [], deliveries: {}, ticker: null, triggeredAt: null,
    sourceUrl: null, companyName: null, eventDate: null, eventDateSource: null, eventForm: null,
    createdAt: '2026-10-01T12:00:00Z', ...overrides,
});

beforeEach(() => {
    vi.clearAllMocks();
    state.query = '';
    api.getUserAlertsResult.mockReset().mockResolvedValue({ ok: true, alerts: [alert] });
    api.getTelegramStatus.mockReset().mockResolvedValue(null);
    api.getRecentTriggeredAlerts.mockReset().mockResolvedValue([]);
    api.getAlertBacklogSummary.mockReset().mockResolvedValue(backlogEmpty);
    api.archiveAlertBacklog.mockReset().mockResolvedValue({ archived: 0 });
    api.bulkSnoozeAutomaticRules.mockReset().mockResolvedValue({ snoozed: 0 });
    api.bulkUnsnoozeAutomaticRules.mockReset().mockResolvedValue({ restored: 0 });
    api.createAlertResult.mockReset().mockResolvedValue({ ok: true, alert });
    // El alta de precio exige precio actual evaluado para el símbolo.
    api.getAlertTickerQuote.mockReset().mockImplementation(async (symbol: string) => ({
        symbol, price: 150, currency: 'USD', tradingDate: '2026-12-01',
    }));
    api.deleteAlert.mockReset().mockResolvedValue(undefined);
});

async function load() {
    render(<AlertsManager />);
    return (await loadedRows())[0];
}
function renderForCreate() {
    api.getTelegramStatus.mockResolvedValue({ configured: true });
    render(<AlertsManager />);
}

async function submitCreate() {
    const button = await screen.findByRole('button', { name: 'Crear alerta' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    return button;
}

async function create() {
    state.query = 'symbol=AAPL&type=price_above&value=150';
    renderForCreate();
    return submitCreate();
}

describe('alerts manager load and mutation contracts', () => {
    it.each([
        ['session', 'Tu sesión ha caducado. Vuelve a entrar para ver tus alertas.'],
        ['forbidden', 'No tienes permiso para ver estas alertas.'],
        ['rate', 'Demasiadas peticiones. Espera un momento y reintenta.'],
        ['offline', 'No se pudieron cargar tus alertas. Reintenta en unos segundos.'],
        ['unknown', 'No se pudieron cargar tus alertas. Reintenta en unos segundos.'],
    ])('keeps the proven load cause %s and offers retry without duplicate toasts', async (cause, message) => {
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: false, cause });
        render(<AlertsManager />);
        expect(await screen.findByRole('alert')).toHaveTextContent(message);
        if (cause === 'session') expect(screen.getByRole('link', { name: 'Iniciar sesión' })).toHaveAttribute('href', '/sign-in');
        else expect(screen.queryByRole('link', { name: 'Iniciar sesión' })).not.toBeInTheDocument();
        expect(showErrorToast).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await loadedRows();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('shows a neutral load failure if the action throws, not a false empty list', async () => {
        api.getUserAlertsResult.mockRejectedValueOnce(new Error('synthetic backend failure'));
        render(<AlertsManager />);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudieron cargar tus alertas');
        expect(screen.queryByText('No tienes alertas configuradas')).not.toBeInTheDocument();
        expect(toast.error).not.toHaveBeenCalled();
    });

    it('does not lose rules when optional Telegram/history reads fail', async () => {
        api.getTelegramStatus.mockRejectedValueOnce(new Error('offline'));
        api.getRecentTriggeredAlerts.mockRejectedValueOnce(new Error('offline'));
        await load();
        expect(screen.getByText('AAPL: Precio por encima de 150')).toBeVisible();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('creates once, closes the form and refreshes only after server success', async () => {
        let finish!: (result: unknown) => void;
        api.createAlertResult.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
        const button = await create();
        await waitFor(() => expect(button).toBeDisabled());
        expect(screen.getByRole('dialog')).toBeVisible();
        fireEvent.click(button);
        expect(api.createAlertResult).toHaveBeenCalledTimes(1);
        expect(toast.success).not.toHaveBeenCalled();
        await act(async () => { finish({ ok: true, alert }); });
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'AAPL', condition: { operator: '>', value: 150 } }));
        expect(toast.success).toHaveBeenCalledWith('Alerta creada');
        expect(api.getUserAlertsResult.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    it('keeps duplicate rejection inside the form without a false success', async () => {
        api.createAlertResult.mockResolvedValueOnce({ ok: false, cause: 'duplicate', message: 'Aviso sintético duplicado' });
        await create();
        await waitFor(() => expect(toast.info).toHaveBeenCalledWith('Aviso sintético duplicado'));
        expect(screen.getByRole('dialog')).toBeVisible();
        expect(toast.success).not.toHaveBeenCalled();
    });

    it('keeps an offline create retry reachable inside the modal', async () => {
        api.createAlertResult.mockRejectedValueOnce(new AppError('synthetic outage', 'RESEARCH_API_ERROR', 503));
        await create();
        const retry = await screen.findByRole('button', { name: 'Reintentar' });
        const failure = retry.closest<HTMLElement>('[role=alert]')!;
        // Finding the committed alert does not mean its passive focus effect
        // has run yet (the modal may still have its initial symbol focus).
        await waitFor(() => expect(failure).toHaveFocus());
        expect(screen.getByRole('dialog')).toContainElement(failure);
        fireEvent.click(within(failure).getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(api.createAlertResult).toHaveBeenCalledTimes(2);
        expect(showErrorToast).not.toHaveBeenCalled();
    });

    it('routes a non-offline create exception to the mutation error surface', async () => {
        const error = new Error('synthetic business exception');
        api.createAlertResult.mockRejectedValueOnce(error);
        await create();
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledWith(error, expect.objectContaining({ duplicateMessage: 'Ya tienes esta alerta configurada.' })));
        expect(screen.getByRole('dialog')).toBeVisible();
    });

    it('does not delete on the first click or cancel; deletes after explicit confirmation', async () => {
        await load();
        fireEvent.click(await menuItem(/^Eliminar alerta:/));
        expect(api.deleteAlert).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
        expect(api.deleteAlert).not.toHaveBeenCalled();
        fireEvent.click(await menuItem(/^Eliminar alerta:/));
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: true, alerts: [] });
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        await screen.findByText('No tienes alertas configuradas');
        expect(api.deleteAlert).toHaveBeenCalledExactlyOnceWith('42');
        expect(toast.success).toHaveBeenCalledWith('Alerta eliminada');
    });

    it('keeps the rule and offers a retry when deletion fails', async () => {
        const error = new Error('synthetic deletion failure');
        api.deleteAlert.mockRejectedValueOnce(error);
        await load();
        fireEvent.click(await menuItem(/^Eliminar alerta:/));
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledWith(error, expect.objectContaining({ onRetry: expect.any(Function) })));
        expect(await menuItem(/^Eliminar alerta:/)).toBeEnabled();
        expect(toast.success).not.toHaveBeenCalled();
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => Promise<void>;
        await act(async () => { await retry(); });
        expect(api.deleteAlert).toHaveBeenCalledTimes(2);
    });

    it('names the active Telegram channel once, with access to Channels and no inactive warning', async () => {
        // Contrato vigente: canal activo se nombra una sola vez y enlaza al
        // panel de canales de esta página; «configurado en el servidor» ya
        // no existe (#9703).
        api.getTelegramStatus.mockResolvedValueOnce({ configured: true });
        await load();
        const notices = screen.getAllByTestId('alerts-channels-once');
        expect(notices).toHaveLength(1);
        expect(notices[0]).toHaveTextContent('Canales: En la app · Telegram');
        expect(within(notices[0]).getByRole('link', { name: 'Ir a Canales de entrega' }))
            .toHaveAttribute('href', '#canales-entrega');
        expect(notices[0]).not.toHaveTextContent(/no activado|Sin comprobar/);
    });

    it('does not announce a server-off Telegram; only realizable steps remain', async () => {
        // Un canal apagado en el servidor no se anuncia (no hay acción
        // posible); el aviso conserva solo lo que el usuario sí puede hacer.
        api.getTelegramStatus.mockResolvedValueOnce({ configured: false });
        await load();
        const notice = screen.getByTestId('alerts-channels-once');
        expect(notice).not.toHaveTextContent(/Telegram/);
        expect(screen.queryByText(/Telegram no está configurado/)).not.toBeInTheDocument();
        expect(notice).toHaveTextContent('en tu móvil: aún no hay ningún dispositivo conectado');
        expect(within(notice).getByRole('link', { name: 'Activar avisos en este dispositivo' }))
            .toHaveAttribute('href', '#canales-entrega');
    });

    it('does not turn a missing status into a claim that Telegram is off', async () => {
        // Sin dato no se afirma nada: sin estado de Telegram el aviso de
        // canales no se pinta (ni «sin comprobar» ni «apagado»).
        api.getTelegramStatus.mockResolvedValueOnce(null);
        await load();
        expect(screen.queryByTestId('alerts-channels-once')).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Sin comprobar/ })).not.toBeInTheDocument();
        expect(screen.queryByText('Telegram sin configurar')).not.toBeInTheDocument();
    });

    it('affirms nothing about channels when there are no rules', async () => {
        // Sin reglas el alcance es «none»: el aviso de canales desaparece
        // en vez de afirmar un Telegram que no entregaría nada.
        api.getTelegramStatus.mockResolvedValueOnce({ configured: true });
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: true, alerts: [] });
        render(<AlertsManager />);
        await waitFor(() => expect(api.getUserAlertsResult).toHaveBeenCalled());
        expect(screen.queryByTestId('alerts-channels-once')).not.toBeInTheDocument();
        expect(screen.queryByText(/Telegram configurado/)).not.toBeInTheDocument();
    });

    it('shows stale rule evaluation and saved trigger times, not a fresh successful comparison', async () => {
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: true, alerts: [{ ...alert,
            lastTriggered: '2026-10-02T12:00:00Z', lastEvaluatedAt: '2026-10-03T12:00:00Z',
            lastResultStatus: 'skipped_stale_observation', channels: [], triggerCount: 2,
        }] });
        await load();
        await expandFirst();
        expect(screen.getByText(/el último cierre guardado es antiguo; se evaluará con el cierre de hoy/)).toBeVisible();
        expect(screen.getByText(/Disparada por última vez/)).toBeVisible();
        expect(screen.getByRole('link', { name: 'Ver research →' })).toHaveAttribute('href', '/research/AAPL');
    });

    it('names the last close in the stale note when the rule has one', async () => {
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: true, alerts: [{ ...alert,
            lastEvaluatedAt: '2026-10-03T12:00:00Z', lastCloseDate: '2026-10-02',
            lastResultStatus: 'skipped_stale_observation', channels: [],
        }] });
        await load();
        await expandFirst();
        expect(screen.getByText(/último cierre .*2026.*; se evaluará con el cierre de hoy/)).toBeVisible();
        expect(screen.queryByText(/guardado es antiguo/)).not.toBeInTheDocument();
    });

    it('preserves source links and distinguishes delivery evidence from absent records', async () => {
        api.getRecentTriggeredAlerts.mockResolvedValueOnce([
            delivery({ channels: ['email', 'telegram', 'push', 'in_app'], deliveries: {
                email: { status: 'delivered' }, telegram: { status: 'failed', error: 'synthetic failure' },
                in_app: { status: 'unknown', error: 'dispatch_error' },
            }, ticker: 'AAPL', sourceUrl: 'https://source.example.invalid/document', triggeredAt: '2026-10-02T12:00:00Z' }),
            delivery({ id: 2, title: 'Noticia sobre AAPL: Titular sintético', alert_type: 'tracked_news', ticker: 'AAPL', eventHeadline: 'Titular sintético' }),
            delivery({ id: 3 }),
        ]);
        await load();
        // La evidencia de entrega vive en el detalle del aviso (la fila no
        // repite chips: ruido), con el motivo visible también si el motor
        // devuelve un texto desconocido.
        const details = screen.getAllByText('Ver detalles de la alerta');
        expect(details).toHaveLength(3);
        fireEvent.click(details[0]);
        expect(screen.getByTestId('delivery-evidence-email')).toHaveTextContent('Correo: entregada');
        // Un motivo desconocido nunca se pinta en crudo (salida libre del
        // proveedor o destinos en registros heredados): etiqueta genérica.
        expect(screen.getByTestId('delivery-evidence-telegram')).toHaveTextContent('Telegram: fallida · Motivo de entrega no disponible');
        expect(screen.queryByText(/synthetic failure/)).not.toBeInTheDocument();
        expect(screen.getByTestId('delivery-evidence-push')).toHaveTextContent('Notificación: sin registro de entrega');
        expect(screen.getByTestId('delivery-evidence-in_app')).toHaveTextContent(
            'En la app: entrega sin confirmar · No se pudo confirmar el resultado del envío');
        expect(document.querySelector('[title*="synthetic failure"]')).toBeNull();
        fireEvent.click(details[1]);
        fireEvent.click(details[2]);
        expect(screen.getAllByTestId('delivery-evidence-none')).toHaveLength(2);
        // Enlaces: la fuente del evento se conserva; sin fuente no se
        // inventa URL y el titular no enlaza.
        expect(screen.getByRole('link', { name: /Abrir fuente del evento/ })).toHaveAttribute('href', 'https://source.example.invalid/document');
        expect(screen.getByRole('link', { name: /Abrir fuente del evento/ })).toHaveAttribute('rel', 'noopener noreferrer');
        expect(screen.getByText('Titular sintético')).toBeVisible();
        expect(screen.getByText('Titular sintético')).not.toHaveAttribute('href');
    });

    it('creates from the empty state and updates the chosen ticker and localized price', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [] });
        renderForCreate();
        fireEvent.click(await screen.findByRole('button', { name: 'Crear la primera alerta' }));
        fireEvent.change(screen.getByLabelText('Símbolo'), { target: { value: 'aapl' } });
        expect(screen.getByLabelText('Símbolo')).toHaveValue('AAPL');
        fireEvent.click(screen.getByRole('button', { name: 'Seleccionar ticker sintético' }));
        expect(screen.getByLabelText('Símbolo')).toHaveValue('MSFT');
        fireEvent.change(screen.getByLabelText('Precio (divisa de la cotización)'), { target: { value: '152,50' } });
        await submitCreate();
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledWith({ symbol: 'MSFT', type: 'price_above', condition: { operator: '>', value: 152.5 } }));
    });

    it.each([
        ['price_below', 'Precio por debajo de', '<'],
        ['price_above', 'Precio por encima de', '>'],
        ['news', 'Nueva noticia', '<'],
        ['earnings', 'Resultados', '<'],
    ])('syncs type selection %s with its request semantics', async (type, label, operator) => {
        state.query = 'symbol=AAPL&type=price_change&value=150';
        renderForCreate();
        const selector = await screen.findByRole('combobox', { name: 'Tipo de alerta' });
        fireEvent.click(selector);
        fireEvent.click(await screen.findByRole('option', { name: label }));
        await submitCreate();
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ type, condition: { operator, value: type === 'news' || type === 'earnings' ? '150' : 150 } })));
    });

    it('preserves the percentage direction selected by the user', async () => {
        state.query = 'symbol=AAPL&type=price_above&value=5';
        renderForCreate();
        fireEvent.click(await screen.findByRole('combobox', { name: 'Tipo de alerta' }));
        fireEvent.click(await screen.findByRole('option', { name: 'Cambio de precio %' }));
        fireEvent.click(screen.getByRole('combobox', { name: 'Operador' }));
        fireEvent.click(await screen.findByRole('option', { name: 'Menor que (<)' }));
        await submitCreate();
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ type: 'price_change', condition: { operator: '<', value: 5 } })));
    });

    it.each(['0', '-1', 'not-a-number'])('rejects invalid price %s without creating a rule', async (value) => {
        state.query = `symbol=AAPL&type=price_below&value=${value}`;
        renderForCreate();
        await submitCreate();
        await waitFor(() => expect(toast.error).toHaveBeenCalledWith(value === 'not-a-number' ? 'Introduce un valor numérico válido' : 'El precio debe ser mayor que 0'));
        expect(api.createAlertResult).not.toHaveBeenCalled();
    });

    it('renders rule kinds and both percentage directions without mislabeling unknown types', async () => {
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: true, alerts: [
            { ...alert, _id: '1', type: 'price_change', condition: { operator: '>', value: 5 } },
            { ...alert, _id: '2', type: 'price_change', condition: { operator: '<', value: 5 } },
            { ...alert, _id: '3', type: 'news' },
            { ...alert, _id: '4', type: 'earnings' },
            { ...alert, _id: '5', type: 'unknown_from_old_data', symbol: '' },
        ] });
        render(<AlertsManager />);
        // Las 4 reglas con ticker son del mismo valor: la lista las agrupa y hay que abrir el grupo.
        fireEvent.click(await screen.findByRole('button', { name: 'Ver las 4 alertas de AAPL' }));
        expect(await screen.findByText('AAPL: Variación superior al 5 %')).toBeVisible();
        expect(screen.getByText('AAPL: Variación inferior al 5 %')).toBeVisible();
        expect(screen.getByText('AAPL: Nueva noticia')).toBeVisible();
        expect(screen.getByText('AAPL: Resultados')).toBeVisible();
        expect(screen.queryByRole('button', { name: /Ejecutar revisión de expectativas/ })).toBeNull();
    });

});
