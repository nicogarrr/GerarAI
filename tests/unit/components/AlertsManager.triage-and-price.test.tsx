import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createAlertResult: vi.fn(),
    deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(),
    getRecentTriggeredAlerts: vi.fn(),
    actOnTriggeredAlert: vi.fn(),
    getAlertAnalysis: vi.fn(),
    getAlertTickerQuote: vi.fn(),
}));
const state = vi.hoisted(() => ({ query: '' }));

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
vi.mock('@/lib/actions/research.actions', () => ({ reviewResearchExpectations: vi.fn() }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({
        id,
        value,
        onValueChange,
        onSelect,
        ariaLabel,
    }: {
        id: string;
        value: string;
        onValueChange: (value: string) => void;
        onSelect: (stock: { symbol: string }) => void;
        ariaLabel: string;
    }) => (
        <>
            <input
                id={id}
                value={value}
                aria-label={ariaLabel}
                onChange={(event) => onValueChange(event.target.value)}
            />
            <button type="button" onClick={() => onSelect({ symbol: 'AAPL' })}>
                Elegir AAPL
            </button>
        </>
    ),
}));
vi.mock('@/components/research/ExternalNewsHeadline', () => ({
    ExternalNewsHeadline: ({ headline, url }: { headline: string; url?: string | null }) => (
        <a href={url ?? undefined}>{headline}</a>
    ),
}));

import AlertsManager from '@/components/alerts/AlertsManager';
import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

const triggeredItem: TriggeredAlertDelivery = {
    id: 99,
    title: 'AAPL supera 150',
    message: 'Cierre en 155',
    severity: 'high',
    status: 'open',
    alert_type: 'price_above',
    channels: ['in_app'],
    deliveries: { in_app: { status: 'delivered' } },
    ticker: 'AAPL',
    triggeredAt: '2026-12-01T15:00:00Z',
    sourceUrl: null,
    companyName: 'Apple',
    eventDate: null,
    eventDateSource: null,
    eventForm: null,
    createdAt: '2026-12-01T15:00:00Z',
};

beforeEach(() => {
    vi.clearAllMocks();
    state.query = '';
    api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [] });
    api.getTelegramStatus.mockResolvedValue(null);
    api.getRecentTriggeredAlerts.mockResolvedValue([triggeredItem]);
    api.actOnTriggeredAlert.mockImplementation(async (_id: number, action: string) => ({
        ...triggeredItem,
        status: action === 'acknowledge' ? 'acknowledged' : 'resolved',
    }));
    api.getAlertAnalysis.mockResolvedValue({
        alert_id: 99,
        versions: [
            {
                id: 1,
                version: 'headline-baseline-v1',
                status: 'ok',
                sections: [{ key: 'resumen', body: 'Movimiento confirmado en cierre.', citation_ids: ['c1'] }],
                citations: [
                    {
                        id: 'c1',
                        kind: 'news',
                        source: 'SEC',
                        url: 'https://www.sec.gov/example',
                        as_of: '2026-12-01',
                        excerpt: 'Extracto verificado',
                    },
                ],
                missing_data: ['Fuente primaria no consultada.'],
                writeback: false,
            },
        ],
    });
    api.getAlertTickerQuote.mockResolvedValue({
        symbol: 'AAPL',
        price: 150,
        currency: 'USD',
        tradingDate: '2026-12-01',
    });
});

describe('AlertsManager: triaje de disparos, análisis y ayuda de precio', () => {
    it('un dominio sin titular no cuenta como crítica; el detalle conserva el grado declarado', async () => {
        api.getRecentTriggeredAlerts.mockResolvedValue([{
            ...triggeredItem, alert_type: 'news_material_update', severity: 'critical',
            title: 'Aviso de prueba', sourceUrl: 'https://example.test/nota', sourceName: 'Fuente de prueba',
        }]);
        render(<AlertsManager />);
        expect(await screen.findByTestId('triggered-severity-summary')).toHaveTextContent('Media ×1');
        expect(screen.getByRole('heading', { level: 4, name: /AAPL/ })).toHaveAccessibleName('AAPL Media ×1');
        expect(screen.queryByText('1 por revisar')).toBeNull();
        expect(screen.getByRole('link', { name: /Abrir fuente del evento · Fuente de prueba/ })).toHaveAttribute('href', 'https://example.test/nota');
        expect(screen.getByText(/no trae titular verificable/)).toBeVisible();
        const detail = screen.getByText('Ver detalles de la alerta');
        expect(screen.getByText('Original: Crítica')).not.toBeVisible();
        fireEvent.click(detail);
        expect(screen.getByText('Original: Crítica')).toBeVisible();
        expect(api.actOnTriggeredAlert).not.toHaveBeenCalled();
    });

    it('permite reconocer y descartar una alerta disparada', async () => {
        render(<AlertsManager />);

        const ack = await screen.findByRole('button', { name: 'Reconocer' });
        expect(ack.className).toContain('min-h-[44px]');
        fireEvent.click(ack);

        await waitFor(() => expect(api.actOnTriggeredAlert).toHaveBeenCalledWith(99, 'acknowledge'));
        expect(await screen.findByText('Reconocida')).toBeInTheDocument();

        const dismiss = screen.getByRole('button', { name: 'Descartar' });
        fireEvent.click(dismiss);

        await waitFor(() => expect(api.actOnTriggeredAlert).toHaveBeenCalledWith(99, 'resolve'));
        // Al resolver el aviso pasa de la cola abierta al histórico.
        fireEvent.click(await screen.findByRole('button', { name: /Ver el resto de esta lista/ }));
        expect(await screen.findByText('Descartada')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Descartar' })).not.toBeInTheDocument();
    });

    it('abre el modal de análisis y muestra secciones, citas y datos faltantes', async () => {
        render(<AlertsManager />);

        const viewBtn = await screen.findByRole('button', { name: 'Ver análisis' });
        fireEvent.click(viewBtn);

        const dialog = await screen.findByRole('dialog');
        expect(within(dialog).getByText('Análisis de la alerta')).toBeInTheDocument();
        expect(await within(dialog).findByText('Movimiento confirmado en cierre.')).toBeInTheDocument();
        expect(within(dialog).getByText('Extracto verificado')).toBeInTheDocument();
        expect(within(dialog).getByText('Fuente primaria no consultada.')).toBeInTheDocument();
        expect(api.getAlertAnalysis).toHaveBeenCalledWith(99);
    });

    it('al elegir un ticker muestra precio actual + divisa y botones de ajuste rápido (-10%, -5%, +5%, +10%)', async () => {
        render(<AlertsManager />);

        const trigger = await screen.findByRole('button', { name: 'Nueva alerta' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);

        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir AAPL' }));

        expect(await within(dialog).findByText('Precio actual: 150 USD')).toBeInTheDocument();
        const minusTen = within(dialog).getByRole('button', { name: 'Fijar umbral -10% respecto al precio actual' });
        const plusTen = within(dialog).getByRole('button', { name: 'Fijar umbral +10% respecto al precio actual' });
        expect(minusTen.className).toContain('min-h-[44px]');
        expect(plusTen.className).toContain('min-h-[44px]');

        fireEvent.click(minusTen);
        expect(within(dialog).getByLabelText('Precio (divisa de la cotización)')).toHaveValue('135,00');

        fireEvent.click(plusTen);
        expect(within(dialog).getByLabelText('Precio (divisa de la cotización)')).toHaveValue('165,00');
    });

    async function openWithQuote() {
        api.getTelegramStatus.mockResolvedValue({ configured: true });
        api.createAlertResult.mockResolvedValue({ ok: true, alert: { id: 1 } });
        render(<AlertsManager />);
        const trigger = await screen.findByRole('button', { name: 'Nueva alerta' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir AAPL' }));
        await within(dialog).findByText('Precio actual: 150 USD');
        await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Crear alerta' })).toBeEnabled());
        return dialog;
    }

    it('el atajo -10% con el tipo por defecto crea una alerta «por debajo de» (no una que ya se cumple)', async () => {
        const dialog = await openWithQuote();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Fijar umbral -10% respecto al precio actual' }));
        fireEvent.click(within(dialog).getByRole('button', { name: 'Crear alerta' }));
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledTimes(1));
        expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ type: 'price_below', condition: { operator: '<', value: 135 } }));
    });

    it('el atajo +5% tras un -10% vuelve a «por encima de»', async () => {
        const dialog = await openWithQuote();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Fijar umbral -10% respecto al precio actual' }));
        fireEvent.click(within(dialog).getByRole('button', { name: 'Fijar umbral +5% respecto al precio actual' }));
        fireEvent.click(within(dialog).getByRole('button', { name: 'Crear alerta' }));
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledTimes(1));
        expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ type: 'price_above', condition: { operator: '>', value: 157.5 } }));
    });
});
