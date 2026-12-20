import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import AlertsManager from '@/components/alerts/AlertsManager';
import { LocaleProvider } from '@/lib/i18n/client';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { AlertsInboxArrival } from '@/lib/alerts/alerts-overview-fetch';
import type { AlertInboxMeta } from '@/lib/alerts/inbox';

const mocks = vi.hoisted(() => ({ overview: vi.fn(), mutate: vi.fn(), channels: vi.fn(), inbox: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlertResult: mocks.mutate, setAlertSnooze: mocks.mutate, updateAlert: mocks.mutate,
    deleteAlert: mocks.mutate, actOnTriggeredAlert: mocks.mutate, getAlertBacklogSummary: vi.fn(async () => null),
}));
vi.mock('@/lib/alerts/alerts-overview-fetch', () => ({ fetchAlertsOverview: mocks.overview }));
vi.mock('@/lib/alerts/alerts-inbox-fetch', () => ({ fetchAlertInbox: mocks.inbox }));
vi.mock('@/lib/alerts/delivery-channels-fetch', () => ({ fetchDeliveryChannels: mocks.channels }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Símbolo" /> }));

const rule: Alert = {
    _id: '1', symbol: 'AAPL', type: 'price_below', condition: { operator: '<', value: 120 },
    isActive: true, createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    channels: ['in_app'], triggerCount: 1,
};
const delivery = (id: number, ticker: string, severity: string): TriggeredAlertDelivery => ({
    id, title: `Aviso ${ticker}`, message: '', severity, status: 'open', alert_type: 'price_below',
    channels: [], deliveries: {}, ticker, triggeredAt: null, sourceUrl: null, companyName: null,
    eventDate: null, eventDateSource: null, eventForm: null, createdAt: rule.createdAt,
});
const pageMeta = (critical: number, high: number): AlertInboxMeta => ({
    total: critical + high, offset: 0, limit: 15, priorityOnly: true,
    openCount: { open: critical + high, critical, high, medium: 0, low: 0, info: 0 },
    asOf: null, stale: false,
});
const exact = [delivery(1, 'AAPL', 'critical'), delivery(2, 'NVDA', 'high')];
const sample = [delivery(3, 'MSFT', 'critical')];

// Regresión 2026-12-17: en cada refresco de fondo, si el overview
// (ligero) llegaba antes que la bandeja exacta (pesada), la vista se
// degradaba a la muestra: contadores fuera, «Muestra de avisos
// recientes. Calculando el total…» y tarjetas de la muestra, hasta que
// la exacta volvía. Y si la bandeja fallaba, los contadores conocidos
// se perdían hasta reintentar.
it('un refresco de fondo conserva la bandeja exacta y sus contadores hasta que llega la nueva', async () => {
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.overview.mockResolvedValueOnce({
        result: { ok: true, alerts: [rule] }, telegramStatus: null, recent: exact, page: pageMeta(1, 1),
    });
    render(<AlertsManager userId="test-user-refresh" deliveryChannels={<button>Canales</button>} />);
    expect(await screen.findByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 2');
    expect(screen.getByRole('heading', { name: /^NVDA\b/ })).toBeVisible();

    // El buscador por ticker filtra TODA la bandeja en servidor, no
    // solo la página cargada: el NVDA devuelto (id 9) ni siquiera
    // estaba en la primera página pintada.
    mocks.inbox.mockImplementation(async (_offset: number, _priority: boolean, _signal: unknown, search = '') => {
        if (search === 'NVDA') {
            return {
                recent: [delivery(9, 'NVDA', 'high')],
                page: { ...pageMeta(1, 1), query: 'NVDA', filteredTotal: 1 },
            };
        }
        if (search === 'ZZZZ') {
            return { recent: [], page: { ...pageMeta(1, 1), query: 'ZZZZ', filteredTotal: 0 } };
        }
        return { recent: exact, page: pageMeta(1, 1) };
    });
    const search = screen.getByPlaceholderText('Buscar ticker');
    fireEvent.change(search, { target: { value: 'NVDA' } });
    expect(await screen.findByText(/Filtro «NVDA» en toda la bandeja: 1\./, {}, { timeout: 3000 })).toBeVisible();
    expect(mocks.inbox).toHaveBeenCalledWith(0, true, undefined, 'NVDA');
    expect(screen.getByRole('heading', { name: /^NVDA\b/ })).toBeVisible();
    expect(screen.queryByRole('heading', { name: /^AAPL\b/ })).not.toBeInTheDocument();
    // El resumen global no se encoge al buscar.
    expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 2');
    fireEvent.change(search, { target: { value: 'ZZZZ' } });
    expect(await screen.findByText(/Ningún aviso de la bandeja coincide con «ZZZZ»/, {}, { timeout: 3000 })).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Reconocer' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Quitar búsqueda' }));
    expect(await screen.findByRole('heading', { name: /^AAPL\b/ }, { timeout: 3000 })).toBeVisible();
    expect(screen.getByRole('heading', { name: /^NVDA\b/ })).toBeVisible();

    let arrive!: (arrival: AlertsInboxArrival) => void;
    mocks.overview.mockImplementationOnce(async (
        _preview: unknown, onInbox: (arrival: AlertsInboxArrival) => void,
    ) => {
        arrive = onInbox;
        return {
            result: { ok: true, alerts: [rule] }, telegramStatus: null,
            recent: sample, page: null, inboxPending: true,
        };
    });
    await act(async () => {
        window.dispatchEvent(new Event('gerarai:alert-rules-refresh'));
    });
    await waitFor(() => expect(mocks.overview).toHaveBeenCalledTimes(2));
    // Overview ya resolvió y la exacta sigue en vuelo: nada de muestra.
    expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 2');
    expect(screen.getByRole('heading', { name: /^NVDA\b/ })).toBeVisible();
    expect(screen.queryByRole('heading', { name: /^MSFT\b/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Muestra de avisos recientes/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Calculando el total de la bandeja/)).not.toBeInTheDocument();
    // Con la bandeja exacta pintada, el refresco de fondo no deshabilita
    // el triaje: Reconocer/Descartar siguen activos sobre la exacta.
    for (const button of screen.getAllByRole('button', { name: 'Reconocer' })) {
        expect(button).toBeEnabled();
    }
    for (const button of screen.getAllByRole('button', { name: 'Descartar' })) {
        expect(button).toBeEnabled();
    }

    await act(async () => arrive({ recent: [exact[0]], page: pageMeta(1, 0) }));
    expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 1');
    expect(screen.queryByRole('heading', { name: /^NVDA\b/ })).not.toBeInTheDocument();

    // Si la bandeja nueva falla, el contador conocido se queda con su
    // aviso de error, en vez de desaparecer.
    mocks.overview.mockImplementationOnce(async (
        _preview: unknown, onInbox: (arrival: AlertsInboxArrival) => void,
    ) => {
        arrive = onInbox;
        return {
            result: { ok: true, alerts: [rule] }, telegramStatus: null,
            recent: sample, page: null, inboxPending: true,
        };
    });
    await act(async () => {
        window.dispatchEvent(new Event('gerarai:alert-rules-refresh'));
    });
    await waitFor(() => expect(mocks.overview).toHaveBeenCalledTimes(3));
    await act(async () => arrive({ inboxError: true }));
    expect(screen.getByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 1');
    expect(screen.getByText(/No se ha podido actualizar la bandeja/)).toBeVisible();
    expect(screen.queryByRole('heading', { name: /^MSFT\b/ })).not.toBeInTheDocument();
});

// Regresión: tras un error de carga sin página exacta (motor caído), el
// tick de 60 s / evento online de la campana se descartaba por la guarda
// !loadError y la bandeja quedaba bloqueada hasta recargar a mano, aunque
// el motor ya hubiera vuelto.
it('el refresco de la campana recupera la bandeja tras un error de carga', async () => {
    mocks.overview.mockClear();
    mocks.inbox.mockClear();
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.overview
        .mockResolvedValueOnce({ result: { ok: false, cause: 'offline' }, telegramStatus: null, recent: [] })
        .mockResolvedValueOnce({
            result: { ok: true, alerts: [rule] }, telegramStatus: null, recent: exact, page: pageMeta(1, 1),
        });
    render(<AlertsManager userId="test-user-refresh-recovery" deliveryChannels={<button>Canales</button>} />);
    expect(await screen.findByRole('button', { name: 'Reintentar todo' })).toBeVisible();
    expect(screen.queryByTestId('triggered-severity-summary')).not.toBeInTheDocument();

    await act(async () => {
        window.dispatchEvent(new Event('gerarai:alert-inbox-refresh'));
    });
    expect(await screen.findByTestId('triggered-severity-summary')).toHaveTextContent('Por revisar 2');
    expect(mocks.overview).toHaveBeenCalledTimes(2);
    expect(mocks.inbox).not.toHaveBeenCalled();
});

// Mientras el total se calcula, Reconocer/Descartar no quedan en gris:
// actúan sobre la muestra y la bandeja exacta se relee ya triada.
it('con el total calculando, descartar sobre la muestra funciona y relee la exacta', async () => {
    const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
    const freshSample = [{ ...sample[0], createdAt: recent, triggeredAt: recent }];
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.overview.mockImplementationOnce(async (preview: (data: unknown) => void) => {
        preview({
            result: { ok: true, alerts: [rule] }, telegramStatus: null, recent: freshSample,
        });
        return {
            result: { ok: true, alerts: [rule] }, telegramStatus: null,
            recent: freshSample, page: null, inboxPending: true,
        };
    });
    mocks.mutate.mockResolvedValue({ ...freshSample[0], status: 'resolved' });
    mocks.inbox.mockResolvedValue({ recent: [], page: pageMeta(0, 0) });
    render(<AlertsManager userId="test-user-preview" deliveryChannels={<button>Canales</button>} />);
    expect(await screen.findByRole('heading', { name: /^MSFT\b/ })).toBeVisible();
    expect(screen.getByText(/Calculando el total de la bandeja… Puedes reconocer o descartar ya\./)).toBeVisible();
    const dismiss = screen.getByRole('button', { name: 'Descartar' });
    expect(screen.getByRole('button', { name: 'Reconocer' })).toBeEnabled();
    expect(dismiss).toBeEnabled();
    fireEvent.click(dismiss);
    await waitFor(() => expect(mocks.mutate).toHaveBeenCalledWith(3, 'resolve'));
    await waitFor(() => expect(screen.queryByRole('heading', { name: /^MSFT\b/ })).not.toBeInTheDocument());
    expect(mocks.inbox).toHaveBeenCalledWith(0, true, undefined, '');
});


it.each([
    ['es', 401, 'Tu sesión ha caducado. Vuelve a entrar para ver tus alertas.'],
    ['es', 403, 'No tienes permiso para ver estas alertas.'],
    ['en', 401, 'Your session has expired. Sign in again to see your alerts.'],
    ['en', 403, 'You do not have permission to view these alerts.'],
] as const)('conserva el aviso de acceso %s/%s cuando termina el overview', async (locale, status, message) => {
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.overview.mockImplementationOnce(async (_preview, arrive: (arrival: AlertsInboxArrival) => void) => {
        arrive({ accessStatus: status });
        throw new Error(`alerts overview http ${status}`);
    });
    render(<LocaleProvider locale={locale}><AlertsManager userId={`fixture-${locale}-${status}`} /></LocaleProvider>);
    expect(await screen.findByText(message, { exact: true })).toBeVisible();
    expect(screen.queryByTestId('triggered-severity-summary')).not.toBeInTheDocument();
    const signIn = document.querySelector('a[href="/sign-in"]');
    if (status === 401) expect(signIn).toBeVisible();
    else expect(signIn).not.toBeInTheDocument();
});


it.each([
    ['HTTP 503', () => Response.json({}, { status: 503 })],
    ['timeout', () => new DOMException('Fixture timed out', 'AbortError')],
    ['section error', () => Response.json({ data: null, error: 'ui.sectionError.server' })],
] as const)('keeps the denied-access card without sign-in when the real fetcher receives a late %s', async (_kind, outcome) => {
    const { fetchAlertsOverview: realOverview } = await vi.importActual<typeof import('@/lib/alerts/alerts-overview-fetch')>('@/lib/alerts/alerts-overview-fetch');
    let finish!: (result: Response | Error) => void;
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.inbox.mockRejectedValueOnce(new Error('alert inbox http 403'));
    mocks.overview.mockImplementationOnce((preview, arrive, search) => realOverview(preview, (result) => {
        arrive(result);
        finish(outcome());
    }, search));
    const overview = new Promise<Response>((resolve, reject) => {
        finish = (result) => { if (result instanceof Error) reject(result); else resolve(result); };
    });
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(overview));
    try {
        render(<LocaleProvider locale="en"><AlertsManager userId="fixture-early-denied" /></LocaleProvider>);
        // Flush the real Promise chain behind the inbox callback as well as
        // the overview catch, rather than reading only the early notice.
        await act(async () => { await overview.catch(() => null); });
        expect(screen.getByText('You do not have permission to view these alerts.', { exact: true })).toBeVisible();
        expect(document.querySelector('a[href="/sign-in"]')).not.toBeInTheDocument();
        expect(screen.queryByTestId('triggered-severity-summary')).not.toBeInTheDocument();
    } finally {
        vi.unstubAllGlobals();
    }
});

it.each([
    ['es', 'Ver historial', 'Reglas de alerta', 'Ninguna regla de alerta coincide con el filtro.'],
    ['en', 'View history', 'Alert rules', 'No alert rule matches the filter.'],
] as const)('distinguishes inbox history from the empty rules list (%s)', async (locale, history, rules, empty) => {
    mocks.channels.mockResolvedValue({ telegramSubs: null, emailStatus: null, pushStatus: null });
    mocks.overview.mockResolvedValueOnce({
        result: { ok: true, alerts: [rule] }, telegramStatus: null, recent: exact, page: pageMeta(1, 1),
    });
    mocks.inbox.mockImplementation(async (_offset, priorityOnly, _signal, query = '') => ({
        recent: query ? [exact[1]] : exact,
        page: { ...pageMeta(1, 1), total: 199, priorityOnly, query, filteredTotal: query ? 1 : null },
    }));
    render(<LocaleProvider locale={locale}><AlertsManager userId={`fixture-history-${locale}`} /></LocaleProvider>);
    fireEvent.click(await screen.findByRole('button', { name: history }));
    await waitFor(() => expect(mocks.inbox).toHaveBeenCalledWith(0, false, undefined, ''));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'NVDA' } });
    await waitFor(() => expect(mocks.inbox).toHaveBeenCalledWith(0, false, undefined, 'NVDA'));
    expect(await screen.findByRole('heading', { name: /^NVDA\b/ })).toBeVisible();
    expect(await screen.findByText(locale === 'es'
        ? 'Filtro «NVDA» en toda la bandeja: 1.'
        : 'Filter “NVDA” across the whole inbox: 1.', { exact: true })).toBeVisible();
    expect(screen.getByRole('region', { name: rules })).toContainElement(screen.getByText(empty, { exact: true }));
});
