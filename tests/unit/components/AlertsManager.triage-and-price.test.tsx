import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createAlertResult: vi.fn(),
    deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(),
    getRecentTriggeredAlerts: vi.fn(),
    fetchAlertInbox: vi.fn(),
    actOnTriggeredAlert: vi.fn(),
    getAlertAnalysis: vi.fn(),
    getAlertTickerQuote: vi.fn(),
    getAlertBacklogSummary: vi.fn(),
}));
const state = vi.hoisted(() => ({
    query: '', page: null as AlertInboxMeta | null, pending: null as Promise<void> | null,
    preview: null as TriggeredAlertDelivery[] | null,
}));

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(state.query), usePathname: () => '/alerts' }));
vi.mock('@/lib/alerts/alerts-inbox-fetch', () => ({ fetchAlertInbox: api.fetchAlertInbox }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: api.getTelegramStatus }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => import('./alerts-price-channel'));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({
    fetchAlertsOverview: async (onPreview?: (preview: unknown) => void) => {
        const alerts = await import('@/lib/actions/alerts.actions');
        const telegram = await import('@/lib/actions/telegram.actions');
        const [result, telegramStatus, recent] = await Promise.all([
            alerts.getUserAlertsResult(),
            telegram.getTelegramStatus().catch(() => null),
            alerts.getRecentTriggeredAlerts(10).catch(() => []),
        ]);
        if (state.pending) {
            onPreview?.({ result, telegramStatus, recent: state.preview ?? recent.slice(0, 1) });
            await state.pending;
        }
        return { result, telegramStatus, recent, page: state.page };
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

import { LocaleProvider } from '@/lib/i18n/client';
import AlertsManager from '@/components/alerts/AlertsManager';
import HeaderAlertsLink from '@/components/layout/HeaderAlertsLink';
import { ALERT_INBOX_REFRESH, ALERTS_RATE_RETRY_MS, type AlertInboxMeta } from '@/lib/alerts/inbox';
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
    state.page = null;
    state.pending = null;
    state.preview = null;
    api.fetchAlertInbox.mockReset();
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
    api.getAlertBacklogSummary.mockResolvedValue({ openFacts: 0, bySeverity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, actionRequired: 0, requiresAction: false, groupedCopies: 0, acknowledgedFacts: 0, staleFacts: 0, archiveCandidates: 0, archiveMinAgeDays: 0, oldestOpenDays: null, rules: { total: 0, mine: 0, automatic: 0, unknown: 0, automaticBulkSnoozed: 0 } });
    api.getAlertTickerQuote.mockResolvedValue({
        symbol: 'AAPL',
        price: 150,
        currency: 'USD',
        tradingDate: '2026-12-01',
    });
});

describe('AlertsManager: triaje de disparos, análisis y ayuda de precio', () => {
    // La lectura recibe offset, alcance, señal opcional y consulta de ticker.
    // Los casos de este bloque no buscan: exigen la consulta vacía, no omitirla.
    const unfilteredPage = (offset: number, priorityOnly: boolean) => [offset, priorityOnly, undefined, ''];
    const metadata = (high: number, offset = 0, priorityOnly = true): AlertInboxMeta => ({
        openCount: { open: high + 1, high, critical: 0, medium: 1, low: 0, info: 0 },
        offset, limit: 15, total: high + 3, priorityOnly, asOf: null, stale: false,
    });
    const batch = (start: number, length: number) => Array.from({ length }, (_, i) => ({
        ...triggeredItem, id: start + i, ticker: `FIX${start + i}`,
    }));

    it.each([['es', /12,4 % de tus posiciones/], ['en', /12\.4% of your positions/]] as const)(
        'IAW-15: el peso de la alerta sigue el idioma elegido (%s)', async (locale, label) => {
            api.getRecentTriggeredAlerts.mockResolvedValue([{ ...triggeredItem, portfolioWeightPct: 12.35 }]);
            state.page = { openCount: { open: 1, high: 1, critical: 0, medium: 0, low: 0, info: 0 }, offset: 0, limit: 15, total: 1, priorityOnly: true, asOf: null, stale: false };
            render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
            expect(await screen.findByText(label)).toBeVisible();
        },
    );

    it.each([
        { locale: 'es', label: 'Alertas', review: 'Por revisar', open: 'Por revisar 148 (Crítica ×14 · Alta ×134)', all: 'Ver historial', bell: 'Alertas: 148 eventos por revisar (crítica o alta) de 4.660 eventos abiertos en la bandeja. No son reglas activas.', next: 'Página siguiente de alertas', range: '16–30 de 148', full: '1–15 de 4.783', low: 'Baja ×2.780' },
        { locale: 'en', label: 'Alerts', review: 'To review', open: 'To review 148 (Critical ×14 · High ×134)', all: 'View history', bell: 'Alerts: 148 events to review (critical or high) out of 4,660 open inbox events. These are not active rules.', next: 'Next alerts page', range: '16–30 of 148', full: '1–15 of 4,783', low: 'Low ×2,780' },
    ] as const)('campana, lector y filtro coinciden sin confundir abiertas con el historial ($locale)', async ({
        locale, label, review, open, all, bell: bellName, next, range, full, low,
    }) => {
        const first = {
            openCount: { open: 4660, critical: 14, high: 134, medium: 1730, low: 2780, info: 2 },
            offset: 0, limit: 15, total: 4783, priorityOnly: true, asOf: null, stale: false,
        };
        state.page = first;
        api.getRecentTriggeredAlerts.mockResolvedValue(batch(1, 15));
        api.fetchAlertInbox
            .mockResolvedValueOnce({ recent: batch(16, 15), page: { ...first, offset: 15 } })
            .mockResolvedValueOnce({ recent: batch(1, 15), page: { ...first, priorityOnly: false } });
        render(<LocaleProvider locale={locale}><HeaderAlertsLink label={label} /><AlertsManager /></LocaleProvider>);

        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^148$/);
        const name = bellName;
        const bell = screen.getByRole('link', { name });
        expect(bell).toHaveAttribute('title', name);
        expect(bell).toHaveAttribute('href', '/alerts');
        const filter = screen.getByRole('button', { name: review });
        expect(filter).toHaveAttribute('aria-pressed', 'true');
        // El paginador publica el resumen global accionable (sin media/baja/info:
        // contar miles era ruido, comentario de AlertInboxPager).
        expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent(open);
        expect(document.getElementById('disparadas')).not.toHaveTextContent(/4[.,](660|783)/);
        fireEvent.click(screen.getByRole('button', { name: next }));
        expect(await screen.findByText(range)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: all }));
        expect(await screen.findByText(full)).toBeVisible();
        const summary = screen.getByTestId('triggered-severity-summary');
        expect(summary).toHaveTextContent(open);
        // Titular accionable primero: el resumen precede a los filtros.
        expect(summary.compareDocumentPosition(filter) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(bell).toHaveAccessibleName(name);
        expect(filter).toHaveAttribute('aria-pressed', 'false');
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(15, true), unfilteredPage(0, false)]);
        expect(api.actOnTriggeredAlert).not.toHaveBeenCalled();
    });

    it.each([
        { locale: 'es', empty: 'No hay alertas por revisar.', history: 'Ver historial', back: 'Por revisar', retry: 'Reintentar', all: 'Historial completo' },
        { locale: 'en', empty: 'No alerts to review.', history: 'View history', back: 'To review', retry: 'Retry', all: 'Full history' },
    ] as const)('sin prioridad el historial requiere una acción y se puede cerrar ($locale)', async ({
        locale, empty, history, back, retry, all,
    }) => {
        state.page = metadata(0);
        api.getRecentTriggeredAlerts.mockResolvedValue([]);
        api.fetchAlertInbox.mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValueOnce({
                recent: batch(1, 3).map((item, index) => ({
                    ...item, severity: 'medium', status: index === 0 ? 'open' : 'resolved',
                })),
                page: metadata(0, 0, false),
            })
            .mockResolvedValueOnce({ recent: [], page: metadata(0) });
        render(<LocaleProvider locale={locale}><HeaderAlertsLink label="Alertas" /><AlertsManager /></LocaleProvider>);
        expect(await screen.findByText(empty)).toBeVisible();
        expect(screen.queryByTestId('alerts-badge')).toBeNull();
        expect(screen.queryByText(all)).toBeNull();
        expect(api.fetchAlertInbox).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: history }));
        const retryButton = await screen.findByRole('button', { name: retry });
        expect(screen.queryByText(all)).toBeNull();
        expect(screen.getByRole('button', { name: history })).toBeVisible();
        fireEvent.click(retryButton);
        expect(await screen.findByRole('button', { name: all })).toHaveAttribute('aria-pressed', 'true');
        // Sin hechos accionables no hay resumen global: la lectura se prueba
        // porque el historial pinta sus filas (1 abierta + 2 resueltas).
        expect(await screen.findByRole('heading', { name: /FIX1/ })).toBeVisible();
        expect(screen.getAllByRole('heading', { name: /FIX/ }).length).toBe(3);
        fireEvent.click(screen.getByRole('button', { name: back }));
        expect(await screen.findByText(empty)).toBeVisible();
        expect(screen.queryByText(all)).toBeNull();
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, false), unfilteredPage(0, false), unfilteredPage(0, true)]);
        expect(api.actOnTriggeredAlert).not.toHaveBeenCalled();
    });

    it('sin historial el acceso al historial se mantiene; refrescar no inventa pendientes ni solicita el histórico', async () => {
        const empty = { ...metadata(0), total: 0, openCount: { ...metadata(0).openCount, open: 0, medium: 0 } };
        state.page = empty;
        api.getRecentTriggeredAlerts.mockResolvedValue([]);
        api.fetchAlertInbox.mockResolvedValueOnce({ recent: batch(1, 1), page: metadata(1) })
            .mockResolvedValueOnce({ recent: [], page: metadata(0) });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        expect(await screen.findByText('No hay alertas por revisar.')).toBeVisible();
        // El acceso al historial no depende de pendiente-vs-total (auditoría
        // 2026-12-15): con 0 hechos el botón se mantiene y abre una lista
        // vacía segura.
        expect(screen.getByRole('button', { name: 'Ver historial' })).toBeVisible();
        fireEvent(window, new Event(ALERT_INBOX_REFRESH));
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent('1');
        fireEvent(window, new Event(ALERT_INBOX_REFRESH));
        expect(await screen.findByText('No hay alertas por revisar.')).toBeVisible();
        expect(screen.queryByTestId('alerts-badge')).toBeNull();
        expect(screen.getByRole('button', { name: 'Ver historial' })).toBeVisible();
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, true)]);
    });

    it('la muestra de seguimiento no aparece como tarea mientras llega el total', async () => {
        let finish!: () => void;
        state.pending = new Promise<void>((resolve) => { finish = resolve; });
        state.page = metadata(0);
        state.preview = [{ ...triggeredItem, severity: 'medium' }];
        api.getRecentTriggeredAlerts.mockResolvedValue([]);
        render(<AlertsManager />);
        expect(await screen.findByText(/Calculando el total/)).toBeVisible();
        expect(screen.queryByRole('heading', { name: /AAPL/ })).toBeNull();
        expect(screen.queryByText('No hay alertas por revisar.')).toBeNull();
        finish();
        expect(await screen.findByText('No hay alertas por revisar.')).toBeVisible();
    });

    it('ofrece una muestra rotulada mientras calcula el total, sin publicarla en la campana', async () => {
        let finish!: () => void;
        state.pending = new Promise<void>((resolve) => { finish = resolve; });
        state.page = metadata(2);
        // The provisional sample only includes actionable recent alerts.
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        api.getRecentTriggeredAlerts.mockResolvedValue(batch(10, 2).map((item) => ({
            ...item, createdAt: recent, triggeredAt: recent,
        })));
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);

        expect(await screen.findByText('Muestra de avisos recientes. Calculando el total de la bandeja… Puedes reconocer o descartar ya.')).toBeVisible();
        expect(screen.getByRole('heading', { name: 'FIX10· Precio' })).toBeVisible();
        expect(screen.getByRole('button', { name: 'Reconocer' })).toBeEnabled();
        expect(screen.getByRole('button', { name: 'Descartar' })).toBeEnabled();
        expect(screen.getByRole('button', { name: 'Reconocer' })).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument();
        expect(screen.queryByTestId('triggered-severity-summary')).not.toBeInTheDocument();
        expect(screen.queryByText(/1 por revisar/)).not.toBeInTheDocument();
        fireEvent(window, new Event('focus'));
        expect(api.fetchAlertInbox).not.toHaveBeenCalled();

        finish();
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent('2');
        expect(screen.getByRole('button', { name: 'Por revisar' })).toBeEnabled();
        expect(screen.getAllByRole('button', { name: 'Reconocer' })).toHaveLength(2);
        expect(screen.getAllByRole('button', { name: 'Reconocer' })[0]).toBeEnabled();
        expect(screen.queryByText(/Calculando el total/)).not.toBeInTheDocument();
        expect(api.getTelegramStatus).toHaveBeenCalledTimes(1);
    });

    it('reconocer en la muestra pide el total exacto y una llegada anterior no resucita el aviso', async () => {
        let finishOld!: () => void;
        let finishNew!: (result: { page: AlertInboxMeta; recent: TriggeredAlertDelivery[] }) => void;
        state.pending = new Promise<void>((resolve) => { finishOld = resolve; });
        state.page = metadata(2);
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        const rows = batch(10, 2).map((item) => ({ ...item, createdAt: recent, triggeredAt: recent }));
        api.getRecentTriggeredAlerts.mockResolvedValue(rows);
        api.fetchAlertInbox.mockReturnValueOnce(new Promise((resolve) => { finishNew = resolve; }));
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);

        fireEvent.click(await screen.findByRole('button', { name: 'Reconocer' }));
        await waitFor(() => expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true)]));
        expect(api.actOnTriggeredAlert.mock.calls).toEqual([[10, 'acknowledge']]);
        expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument();
        expect(screen.queryByRole('heading', { name: 'FIX10· Precio' })).not.toBeInTheDocument();
        try {
            await act(async () => { finishOld(); });
            expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument();
            expect(screen.queryByRole('heading', { name: 'FIX10· Precio' })).not.toBeInTheDocument();
        } finally {
            await act(async () => { finishNew({ page: metadata(1), recent: [rows[1]] }); });
        }
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
        expect(screen.getByRole('heading', { name: 'FIX11· Precio' })).toBeVisible();
    });

    it('al volver a la pestaña combina focus y visibilitychange sin ocultar la siguiente visita', async () => {
        state.page = metadata(1);
        api.getRecentTriggeredAlerts.mockResolvedValue(batch(1, 1));
        api.fetchAlertInbox
            .mockResolvedValueOnce({ recent: batch(1, 2), page: metadata(2) })
            .mockResolvedValueOnce({ recent: batch(1, 3), page: metadata(3) });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent('1');
        const now = Date.now();
        const clock = vi.spyOn(Date, 'now').mockReturnValue(now);
        try {
            fireEvent(window, new Event('focus'));
            fireEvent(document, new Event('visibilitychange'));
            await waitFor(() => expect(screen.getByTestId('alerts-badge')).toHaveTextContent('2'));
            // Si la respuesta es rápida, el segundo evento incluso puede llegar después.
            clock.mockReturnValue(now + 100);
            fireEvent(document, new Event('visibilitychange'));
            expect(api.fetchAlertInbox).toHaveBeenCalledTimes(1);
            clock.mockReturnValue(now + 2_000);
            fireEvent(document, new Event('visibilitychange'));
            fireEvent(window, new Event('focus'));
            await waitFor(() => expect(screen.getByTestId('alerts-badge')).toHaveTextContent('3'));
            expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, true)]);
            expect(api.getTelegramStatus).toHaveBeenCalledTimes(1);
        } finally {
            clock.mockRestore();
        }
    });

    it('mantiene campana y resumen global al paginar y cambiar el filtro sin releer canales', async () => {
        state.page = metadata(33);
        api.getRecentTriggeredAlerts.mockResolvedValue(batch(1, 15));
        api.fetchAlertInbox
            .mockResolvedValueOnce({ recent: batch(16, 15), page: metadata(33, 15) })
            .mockResolvedValueOnce({ recent: batch(31, 3), page: metadata(33, 30) })
            .mockResolvedValueOnce({ recent: batch(1, 15), page: metadata(33, 0, false) });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);

        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent('33');
        expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 33 (Alta ×33)');
        expect(screen.getByRole('button', { name: 'Por revisar' })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByText('1–15 de 33')).toBeVisible();
        expect(screen.getByRole('button', { name: 'Página anterior de alertas' })).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(screen.getByRole('button', { name: 'Página siguiente de alertas' }));
        expect(await screen.findByText('16–30 de 33')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Página siguiente de alertas' }));
        expect(await screen.findByText('31–33 de 33')).toBeVisible();
        expect(screen.getByRole('button', { name: 'Página siguiente de alertas' })).toHaveAttribute('aria-disabled', 'true');
        expect(screen.getAllByRole('button', { name: 'Reconocer' })).toHaveLength(3);
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent('33');
        fireEvent.click(screen.getByRole('button', { name: 'Ver historial' }));
        expect(await screen.findByText('1–15 de 36')).toBeVisible();
        expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 33 (Alta ×33)');
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(15, true), unfilteredPage(30, true), unfilteredPage(0, false)]);
        expect(api.getTelegramStatus).toHaveBeenCalledTimes(1);
        expect(api.actOnTriggeredAlert).not.toHaveBeenCalled();
    });

    it('un silencio caducado ya proyectado abierto admite triaje y la última alta solo sale al cerrarse el hecho', async () => {
        state.page = metadata(1);
        // Contrato del GET: el silencio caducado sale abierto sin cambiar su fila.
        const expired = { ...triggeredItem, title: 'Expiró el silencio', status: 'open', groupedCount: 1 };
        api.getRecentTriggeredAlerts.mockResolvedValue([expired]);
        api.fetchAlertInbox
            .mockResolvedValueOnce({ page: metadata(1), recent: [{ ...triggeredItem, id: 101, ticker: 'REST' }] })
            .mockResolvedValueOnce({ page: metadata(0), recent: [] });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent('1');
        fireEvent.click(screen.getByRole('button', { name: 'Reconocer' }));
        expect(await screen.findByRole('heading', { name: 'REST· Precio' })).toBeInTheDocument();
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent('1');
        fireEvent.click(screen.getByRole('button', { name: 'Descartar' }));
        await waitFor(() => expect(screen.queryByTestId('alerts-badge')).toBeNull());
        expect(screen.getByText('No hay alertas por revisar.')).toBeVisible();
        expect(screen.getByRole('button', { name: 'Ver historial' })).toBeVisible();
        expect(api.actOnTriggeredAlert.mock.calls).toEqual([[99, 'acknowledge'], [101, 'resolve']]);
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, true)]);
    });

    it('un fallo de paginación conserva el último dato y permite reintentar sin accionar', async () => {
        state.page = metadata(16);
        api.getRecentTriggeredAlerts.mockResolvedValue(batch(1, 15));
        api.fetchAlertInbox.mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValueOnce({ page: metadata(16, 15), recent: batch(16, 1) });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        fireEvent.click(await screen.findByRole('button', { name: 'Página siguiente de alertas' }));
        const notice = await screen.findByText('No se ha podido actualizar la bandeja.');
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent('16');
        expect(screen.getByText('1–15 de 16')).toBeVisible();
        fireEvent.click(within(notice).getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(notice).not.toBeInTheDocument());
        expect(screen.getByText('16–16 de 16')).toBeVisible();
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(15, true), unfilteredPage(15, true)]);
        expect(api.actOnTriggeredAlert).not.toHaveBeenCalled();
    });

    it('si falla la lectura tras reconocer, mantiene el último valor bueno descontado y al volver solo reintenta la lectura', async () => {
        // Two recent high alerts make the optimistic count nonzero. A failed
        // reread must not republish that provisional count after invalidation.
        state.page = metadata(2);
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        const alert = { ...triggeredItem, createdAt: recent, triggeredAt: recent };
        api.getRecentTriggeredAlerts.mockResolvedValue([alert, { ...alert, id: 100, ticker: 'NVDA' }]);
        api.fetchAlertInbox.mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValueOnce({ recent: [], page: metadata(0) });
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^2$/);
        const group = screen.getByRole('region', { name: 'AAPL' });
        fireEvent.click(within(group).getByRole('button', { name: 'Reconocer' }));
        expect(await screen.findByText('No se ha podido actualizar la bandeja.')).toBeVisible();
        expect(screen.queryByText('No hay alertas por revisar.')).toBeNull();
        // Último valor bueno ya descontado (2 -> 1): no desaparece
        // mientras la relectura recalcula ni si esa relectura falla.
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
        expect(screen.queryByRole('button', { name: 'Descartar' })).toBeNull();
        fireEvent(window, new Event('online'));
        expect(await screen.findByText('No hay alertas por revisar.')).toBeVisible();
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, true)]);
        expect(api.actOnTriggeredAlert.mock.calls).toEqual([[99, 'acknowledge']]);
    });

    it('una segunda pulsación con historial pendiente no vuelve a pedirlo ni invalida su respuesta', async () => {
        state.page = metadata(2);
        let complete!: (result: { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta }) => void;
        api.fetchAlertInbox.mockReturnValueOnce(new Promise((resolve) => { complete = resolve; }))
            .mockImplementation(() => new Promise(() => {}));
        render(<AlertsManager />);
        const history = await screen.findByRole('button', { name: 'Ver historial' });

        fireEvent.click(history);
        fireEvent.click(history);
        fireEvent.click(history);
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, false)]);
        expect(history).toHaveAttribute('aria-busy', 'true');
        expect(history).toHaveAttribute('aria-pressed', 'false');

        await act(async () => complete({ recent: [triggeredItem], page: metadata(2, 0, false) }));
        const confirmed = await screen.findByRole('button', { name: 'Historial completo' });
        expect(confirmed).toHaveAttribute('aria-pressed', 'true');
        expect(confirmed).toHaveAttribute('aria-busy', 'false');
        expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 2');
    });

    it('tras reconocer, revalida el mismo historial aunque haya una lectura anterior pendiente', async () => {
        state.page = metadata(2, 0, false);
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        const item = { ...triggeredItem, createdAt: recent, triggeredAt: recent };
        api.getRecentTriggeredAlerts.mockResolvedValue([item]);
        type Read = { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta };
        let beforeMutation!: (result: Read) => void;
        let afterMutation!: (result: Read) => void;
        api.fetchAlertInbox
            .mockReturnValueOnce(new Promise((resolve) => { beforeMutation = resolve; }))
            .mockReturnValueOnce(new Promise((resolve) => { afterMutation = resolve; }));
        render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
        expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^2$/);

        fireEvent(window, new Event(ALERT_INBOX_REFRESH));
        expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, false)]);
        fireEvent.click(screen.getByRole('button', { name: 'Reconocer' }));
        await waitFor(() => expect(api.fetchAlertInbox.mock.calls).toEqual([
            unfilteredPage(0, false), unfilteredPage(0, false),
        ]));
        expect(api.actOnTriggeredAlert.mock.calls).toEqual([[99, 'acknowledge']]);

        await act(async () => beforeMutation({ recent: [item], page: metadata(2, 0, false) }));
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
        expect(screen.queryByRole('button', { name: 'Reconocer' })).not.toBeInTheDocument();

        await act(async () => afterMutation({
            recent: [{ ...item, status: 'acknowledged' }], page: metadata(1, 0, false),
        }));
        expect(screen.getByRole('button', { name: 'Historial completo' })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
    });

    it('reintenta la misma vista de historial tras un 429 sin una mutación previa', async () => {
        state.page = metadata(2);
        api.getRecentTriggeredAlerts.mockResolvedValue([triggeredItem]);
        api.fetchAlertInbox.mockRejectedValueOnce(new Error('alert inbox http 429'))
            .mockResolvedValueOnce({ recent: [triggeredItem], page: metadata(2, 0, false) });
        render(<AlertsManager />);
        const history = await screen.findByRole('button', { name: 'Ver historial' });
        vi.useFakeTimers();
        try {
            fireEvent.click(history);
            await act(async () => {});
            expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, false)]);
            await act(async () => vi.advanceTimersByTimeAsync(ALERTS_RATE_RETRY_MS));
            expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, false), unfilteredPage(0, false)]);
            expect(screen.getByRole('button', { name: 'Historial completo' })).toHaveAttribute('aria-pressed', 'true');
        } finally {
            vi.useRealTimers();
        }
    });

    it('no recupera un 429 de una vista que el usuario ya cambió', async () => {
        state.page = metadata(2);
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [{ _id: "1", symbol: "AAPL", type: "price_below", condition: { operator: "<", value: 120 }, isActive: true, createdAt: triggeredItem.createdAt, updatedAt: triggeredItem.createdAt, channels: ["in_app"], triggerCount: 1 }] });
        api.getRecentTriggeredAlerts.mockResolvedValue([triggeredItem]);
        api.fetchAlertInbox.mockRejectedValueOnce(new Error('alert inbox http 429'))
            .mockResolvedValueOnce({ recent: [triggeredItem], page: { ...metadata(2), query: 'AAPL' } });
        render(<AlertsManager />);
        const history = await screen.findByRole('button', { name: 'Ver historial' });
        vi.useFakeTimers();
        try {
            fireEvent.click(history);
            await act(async () => {});
            fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'AAPL' } });
            await act(async () => vi.advanceTimersByTimeAsync(1000));
            expect(api.fetchAlertInbox).toHaveBeenLastCalledWith(0, true, undefined, 'AAPL');
            await act(async () => vi.advanceTimersByTimeAsync(ALERTS_RATE_RETRY_MS));
            expect(api.fetchAlertInbox).toHaveBeenCalledTimes(2);
            expect(api.getUserAlertsResult).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it('un 429 de overview se recupera mediante otra lectura de overview', async () => {
        state.page = metadata(2);
        api.getUserAlertsResult.mockResolvedValueOnce({ ok: false, cause: 'rate' });
        vi.useFakeTimers();
        try {
            render(<AlertsManager />);
            await act(async () => {});
            expect(api.getUserAlertsResult).toHaveBeenCalledTimes(1);
            await act(async () => vi.advanceTimersByTimeAsync(ALERTS_RATE_RETRY_MS));
            expect(api.getUserAlertsResult).toHaveBeenCalledTimes(2);
            expect(api.fetchAlertInbox).not.toHaveBeenCalled();
        } finally {
            vi.useRealTimers();
        }
    });

    it.each(['both-fail', 'reverse-success', 'rate-then-stale'] as const)(
        'el conteo descontado se mantiene recalculando y solo lo sustituye una lectura vigente y verificable al cambiar vista (%s)', async (variant) => {
            state.page = metadata(2);
            const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
            const alert = { ...triggeredItem, createdAt: recent, triggeredAt: recent };
            const other = { ...alert, id: 100, ticker: 'NVDA' };
            api.getRecentTriggeredAlerts.mockResolvedValue([alert, other]);
            type Read = { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta };
            const deferred = () => {
                let resolve!: (read: Read) => void;
                let reject!: (error: Error) => void;
                const promise = new Promise<Read>((a, b) => { resolve = a; reject = b; });
                return { promise, resolve, reject };
            };
            const postMutation = deferred();
            const history = deferred();
            const verifiedHistory = { recent: [other], page: metadata(1, 0, false) };
            api.fetchAlertInbox.mockReturnValueOnce(postMutation.promise).mockReturnValueOnce(history.promise);
            render(<><HeaderAlertsLink label="Alertas" /><AlertsManager /></>);
            expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^2$/);
            fireEvent.click(within(screen.getByRole('region', { name: 'AAPL' })).getByRole('button', { name: 'Reconocer' }));
            await waitFor(() => expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true)]));
            fireEvent.click(screen.getByRole('button', { name: 'Ver historial' }));
            expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, false)]);
            // Recalculando: la campana conserva el valor descontado.
            expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);

            if (variant === 'both-fail') {
                await act(async () => history.reject(new Error('offline')));
                await act(async () => postMutation.reject(new Error('offline')));
                expect(await screen.findByText('No se ha podido actualizar la bandeja.')).toBeVisible();
                expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                expect(screen.queryByText('No hay alertas por revisar.')).not.toBeInTheDocument();
            } else if (variant === 'reverse-success') {
                await act(async () => history.resolve(verifiedHistory));
                expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                await act(async () => postMutation.resolve({ recent: [alert, other], page: metadata(2) }));
                expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                expect(screen.getByRole('button', { name: 'Historial completo' })).toHaveAttribute('aria-pressed', 'true');
            } else {
                vi.useFakeTimers();
                try {
                    await act(async () => history.reject(new Error('alert inbox http 429')));
                    await act(async () => postMutation.resolve({ recent: [alert, other], page: metadata(2) }));
                    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                    api.fetchAlertInbox.mockResolvedValueOnce({ recent: [alert, other], page: { ...metadata(2, 0, false), stale: true } })
                        .mockResolvedValueOnce(verifiedHistory);
                    await act(async () => vi.advanceTimersByTimeAsync(ALERTS_RATE_RETRY_MS - 1));
                    expect(api.fetchAlertInbox).toHaveBeenCalledTimes(2);
                    await act(async () => vi.advanceTimersByTimeAsync(1));
                    expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, false), unfilteredPage(0, false)]);
                    // La copia fechada no sustituye el conteo, pero la
                    // campana tampoco desaparece mientras se verifica.
                    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                    expect(screen.queryByRole('region', { name: 'AAPL' })).not.toBeInTheDocument();
                } finally {
                    vi.useRealTimers();
                }
                fireEvent.click(within(screen.getByText('No se ha podido actualizar la bandeja.')).getByRole('button', { name: 'Reintentar' }));
                expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^1$/);
                expect(api.fetchAlertInbox.mock.calls).toEqual([unfilteredPage(0, true), unfilteredPage(0, false), unfilteredPage(0, false), unfilteredPage(0, false)]);
            }
            expect(api.actOnTriggeredAlert.mock.calls).toEqual([[99, 'acknowledge']]);
        },
    );

    it('un dominio sin titular no cuenta como crítica; el detalle conserva el grado declarado', async () => {
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        api.getRecentTriggeredAlerts.mockResolvedValue([{
            ...triggeredItem, createdAt: recent, triggeredAt: recent,
            alert_type: 'news_material_update', severity: 'critical',
            title: 'Aviso de prueba', sourceUrl: 'https://example.test/nota', sourceName: 'Fuente de prueba',
        }]);
        render(<AlertsManager />);
        expect(await screen.findByTestId('triggered-severity-summary')).toHaveTextContent('Media ×1');
        expect(screen.getByRole('heading', { level: 4, name: /AAPL/ })).toHaveAccessibleName('AAPL· Noticias');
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

    it('descartar no bloquea los demás botones mientras la bandeja se relee', async () => {
        // 2026-12-15: tras «Alerta descartada» toda la lista quedaba en
        // gris hasta que la relectura del historial entero respondía.
        state.page = metadata(2);
        api.getRecentTriggeredAlerts.mockResolvedValue([
            triggeredItem,
            { ...triggeredItem, id: 101, ticker: 'REST', title: 'REST supera 10' },
        ]);
        // La relectura tras descartar no llega nunca en este test.
        api.fetchAlertInbox.mockReturnValue(new Promise(() => {}));
        render(<AlertsManager />);

        const dismissButtons = await screen.findAllByRole('button', { name: 'Descartar' });
        expect(dismissButtons).toHaveLength(2);
        fireEvent.click(dismissButtons[0]);

        await waitFor(() => expect(api.actOnTriggeredAlert).toHaveBeenCalledWith(99, 'resolve'));
        // La descartada sale ya de la bandeja, sin esperar a la relectura.
        await waitFor(() => expect(screen.queryByRole('heading', { name: /AAPL/ })).toBeNull());
        const remaining = screen.getByRole('button', { name: 'Descartar' });
        expect(remaining).toBeEnabled();
        fireEvent.click(remaining);
        await waitFor(() => expect(api.actOnTriggeredAlert).toHaveBeenCalledWith(101, 'resolve'));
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

    it('no muestra la respuesta tardía de otra alerta en el diálogo actual', async () => {
        state.page = metadata(2);
        api.getRecentTriggeredAlerts.mockResolvedValue([
            triggeredItem,
            { ...triggeredItem, id: 101, ticker: 'REST', title: 'REST supera 10' },
        ]);
        let finishFirst!: (result: unknown) => void;
        api.getAlertAnalysis.mockImplementationOnce(() => new Promise(resolve => { finishFirst = resolve; }));
        render(<AlertsManager />);

        const buttons = await screen.findAllByRole('button', { name: 'Ver análisis' });
        fireEvent.click(buttons[0]);
        fireEvent.keyDown(await screen.findByRole('dialog'), { key: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(buttons[1]);

        const dialog = await screen.findByRole('dialog');
        expect(await within(dialog).findByText('Movimiento confirmado en cierre.')).toBeVisible();
        await act(async () => finishFirst({ alert_id: 99, versions: [] }));
        expect(within(dialog).getByText('Movimiento confirmado en cierre.')).toBeVisible();
    });

    it('al elegir un ticker muestra precio actual + divisa y botones de ajuste rápido (-10%, -5%, +5%, +10%)', async () => {
        render(<AlertsManager />);

        const trigger = await screen.findByRole('button', { name: 'Nueva alerta' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);

        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir AAPL' }));

        expect(await within(dialog).findByText('Precio actual: 150 USD')).toBeInTheDocument();
        // La sesión del precio se declara: no es «actual» sin fecha.
        expect(within(dialog).getByText(/Sesión 1 dic 2026/)).toBeInTheDocument();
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

    it.each([
        ['es', 'Fijar umbral -10% respecto al precio actual', 'Precio (divisa de la cotización)', '1.110,60'],
        ['en', 'Set threshold -10% from current price', 'Price (quote currency)', '1,110.60'],
    ] as const)('IAW-15: el prefill del atajo de umbral sigue el idioma elegido (%s)', async (locale, chipAria, inputLabel, expected) => {
        api.getAlertTickerQuote.mockResolvedValue({
            ok: true, symbol: 'AAPL', price: 1234, currency: 'USD', priceCurrency: 'USD',
            companyCurrency: 'USD', fx: 'none', asOf: '2026-12-16T00:00:00Z',
        });
        api.getTelegramStatus.mockResolvedValue({ configured: true });
        api.createAlertResult.mockResolvedValue({ ok: true, alert: { id: 1 } });
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        const trigger = await screen.findByRole('button', { name: locale === 'es' ? 'Nueva alerta' : 'New alert' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir AAPL' }));
        await within(dialog).findByText(locale === 'es' ? 'Precio actual: 1.234 USD' : 'Current price: 1,234 USD');
        fireEvent.click(within(dialog).getByRole('button', { name: chipAria }));
        expect(within(dialog).getByLabelText(inputLabel)).toHaveValue(expected);
    });

    it('el atajo -10% con el tipo por defecto crea una alerta «por debajo de» (no una que ya se cumple)', async () => {
        const dialog = await openWithQuote();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Fijar umbral -10% respecto al precio actual' }));
        fireEvent.click(within(dialog).getByRole('button', { name: 'Crear alerta' }));
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledTimes(1));
        expect(api.createAlertResult).toHaveBeenCalledWith(expect.objectContaining({ type: 'price_below', condition: { operator: '<', value: 135 } }));
    });

    it('sin precio actual no se crea la alerta de precio; al reintentar la cotización sí', async () => {
        api.getAlertTickerQuote.mockResolvedValueOnce(null)
            .mockResolvedValue({ symbol: 'AAPL', price: 150, currency: 'USD', tradingDate: '2026-12-01' });
        api.createAlertResult.mockResolvedValue({ ok: true, alert: { id: 1 } });
        render(<AlertsManager />);
        const trigger = await screen.findByRole('button', { name: 'Nueva alerta' });
        await waitFor(() => expect(trigger).toBeEnabled());
        fireEvent.click(trigger);
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir AAPL' }));
        expect(await within(dialog).findByText('Precio actual: N/D')).toBeInTheDocument();
        const crear = within(dialog).getByRole('button', { name: 'Crear alerta' });
        await waitFor(() => expect(crear).toBeDisabled());
        expect(within(dialog).getByText(/Sin precio actual no se puede crear/)).toBeInTheDocument();
        fireEvent.click(crear);
        expect(api.createAlertResult).not.toHaveBeenCalled();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Reintentar cotización' }));
        expect(await within(dialog).findByText('Precio actual: 150 USD')).toBeInTheDocument();
        await waitFor(() => expect(crear).toBeEnabled());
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
