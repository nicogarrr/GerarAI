import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    createAlertResult: vi.fn(), deleteAlert: vi.fn(), getUserAlertsResult: vi.fn(),
    getTelegramStatus: vi.fn(), getRecentTriggeredAlerts: vi.fn(),
    updateAlert: vi.fn(), setAlertSnooze: vi.fn(), getAlertTickerQuote: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/alerts.actions', () => api);
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: api.getTelegramStatus }));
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
// La creación y la edición esperan a resolver los canales. No usar red ni
// saltar el bloqueo: simular un canal habilitado y esperar a que el botón se active.
vi.mock('@/lib/alerts/delivery-channels-fetch', () => import('./alerts-price-channel'));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ id, value, onValueChange, ariaLabel }: { id: string; value: string; onValueChange: (value: string) => void; ariaLabel: string }) => (
        <input id={id} value={value} aria-label={ariaLabel} onChange={(event) => onValueChange(event.target.value)} />
    ),
}));

import AlertsManager from '@/components/alerts/AlertsManager';
import { menuItem } from './alerts-menu';
import { toast } from 'sonner';
import type { Alert } from '@/lib/actions/alerts.actions';

const make = (id: number, symbol: string, overrides: Partial<Alert> = {}): Alert => ({
    _id: String(id), symbol, type: 'price_above', condition: { operator: '>', value: 100 + id },
    isActive: true, createdAt: '2026-10-01T12:00:00Z', updatedAt: '2026-10-01T12:00:00Z',
    channels: ['in_app'], triggerCount: 0, ...overrides,
});
// 69 reglas: 23 valores x 3 reglas cada uno; 4 disparadas y 1 silenciada.
const many: Alert[] = Array.from({ length: 69 }, (_, k) => make(k + 1, `T${String(k % 23).padStart(2, '0')}`, {
    ...(k >= 60 && k < 64 ? { lastTriggered: `2026-11-${10 + k - 60}T10:00:00Z` } : {}),
    ...(k === 5 ? { snoozedUntil: '2099-01-31T22:59:59.000Z' } : {}),
}));

beforeEach(() => {
    vi.clearAllMocks();
    api.getUserAlertsResult.mockReset().mockResolvedValue({ ok: true, alerts: many });
    api.getTelegramStatus.mockReset().mockResolvedValue(null);
    api.getRecentTriggeredAlerts.mockReset().mockResolvedValue([]);
    api.getAlertTickerQuote.mockReset().mockImplementation(async (symbol: string) => ({
        symbol, price: 100, currency: 'USD', tradingDate: '2026-12-01',
    }));
});

const load = async () => {
    render(<AlertsManager />);
    await screen.findByTestId('alerts-summary');
};
const rowCount = () => screen.queryAllByTestId('alert-row').length + screen.queryAllByTestId('alert-group').length;

describe('lista compacta de alertas', () => {
    it('69 reglas: resumen con totales y solo 10 entradas visibles', async () => {
        await load();
        expect(screen.getByTestId('alerts-summary')).toHaveTextContent('69 reglas en 23 valores · 4 han disparado alguna vez');
        expect(rowCount()).toBe(10);
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 1-10 de 23');
    });

    it('las disparadas van primero (grupos que las contienen arriba)', async () => {
        await load();
        const first = screen.getAllByTestId('alert-group')[0];
        // T14..T17 son los valores con regla disparada (k 60..63 -> k%23 = 14..17); el más reciente primero.
        expect(first).toHaveTextContent('T17 · 3 alertas');
    });

    it('la cabecera del grupo colapsado muestra cuántas están disparadas y silenciadas', async () => {
        await load();
        expect(screen.getAllByTestId('alert-group')[0]).toHaveTextContent('T17 · 3 alertas · Precio por encima de ×3 · 1 ha disparado alguna vez');
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T05' } });
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T05 · 3 alertas · Precio por encima de ×3 · 1 silenciada');
    });

    it('a11y de la cabecera de grupo: recuentos como descripción y sin número huérfano', async () => {
        await load();
        const button = screen.getAllByRole('button', { name: 'Ver las 3 alertas de T17' })[0];
        const described = document.getElementById(button.getAttribute('aria-describedby') ?? '');
        expect(described).toHaveTextContent('1 ha disparado alguna vez');
        expect(described?.textContent).toContain('3\u00a0alertas');
        expect(described?.textContent).toContain('1\u00a0ha disparado alguna vez');
    });

    it('paginación: siguiente página enseña otras 10 y Anterior vuelve', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: 'Página siguiente: Lista de alertas' }));
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 11-20 de 23');
        expect(rowCount()).toBe(10);
        fireEvent.click(screen.getByRole('button', { name: 'Página anterior: Lista de alertas' }));
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 1-10 de 23');
    });

    it('chips: histórico de disparos, Silenciadas y tipo filtran y reinician la página', async () => {
        await load();
        fireEvent.click(screen.getByRole('button', { name: 'Página siguiente: Lista de alertas' }));
        fireEvent.click(screen.getByRole('button', { name: 'Han disparado alguna vez' }));
        expect(screen.getByRole('button', { name: 'Han disparado alguna vez' })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 1-4 de 4');
        fireEvent.click(screen.getByRole('button', { name: 'Silenciadas' }));
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('1 valor');
        fireEvent.click(screen.getByRole('button', { name: 'Precio por encima de' }));
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('de 23');
    });

    it('buscador por ticker y estado vacío con «Quitar filtros»', async () => {
        await load();
        fireEvent.change(screen.getByRole('searchbox', { name: 'Buscar por ticker' }), { target: { value: 't05' } });
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T05 · 3 alertas');
        fireEvent.change(screen.getByRole('searchbox', { name: 'Buscar por ticker' }), { target: { value: 'ZZZ' } });
        expect(screen.getByText('Ninguna alerta coincide con el filtro.').closest('[role="status"]')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Quitar filtros' }));
        expect(rowCount()).toBe(10);
    });

    it('el grupo está colapsado y al abrirlo lista sus reglas', async () => {
        await load();
        fireEvent.change(screen.getByRole('searchbox', { name: 'Buscar por ticker' }), { target: { value: 'T05' } });
        expect(screen.queryAllByTestId('alert-row')).toHaveLength(0);
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T05' }));
        expect(screen.getAllByTestId('alert-row')).toHaveLength(3);
    });

    it('el aviso de canales sale una sola vez, no por tarjeta', async () => {
        api.getTelegramStatus.mockResolvedValueOnce({ configured: false });
        await load();
        // Un aviso, una sola vez: el canal apagado en el servidor no se
        // anuncia (#9703); queda solo la acción realizable (registrar el
        // dispositivo), que enlaza al panel de canales de esta página.
        expect(screen.getAllByTestId('alerts-channels-once')).toHaveLength(1);
        const notice = screen.getByTestId('alerts-channels-once');
        expect(notice).not.toHaveTextContent(/Telegram/);
        expect(notice).not.toHaveTextContent(/no está activado/);
        expect(within(notice).getByRole('link', { name: 'Activar avisos en este dispositivo' }))
            .toHaveAttribute('href', '#canales-entrega');
    });

    it('solo muestra Telegram como canal de precio si está activo y suscrito', async () => {
        api.getTelegramStatus.mockResolvedValueOnce({ configured: true });
        await load();
        const notice = screen.getByTestId('alerts-channels-once');
        expect(notice).toHaveTextContent('Canales: En la app · Telegram');
        expect(notice).not.toHaveTextContent('Sin canal activo');
        expect(within(notice).getByRole('link', { name: 'Ir a Canales de entrega' }))
            .toHaveAttribute('href', '#canales-entrega');
    });

    it('acciones por fila en el menú ⋯: Editar, Silenciar y Eliminar; sin «Ejecutar revisión»', async () => {
        await load();
        fireEvent.change(screen.getByRole('searchbox', { name: 'Buscar por ticker' }), { target: { value: 'T06' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T06' }));
        const toggle = screen.getAllByRole('button', { name: /^Acciones de / })[0];
        fireEvent.click(toggle);
        const menu = screen.getByRole('menu');
        expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Editar', 'Silenciar', 'Eliminar']);
        expect(screen.queryByText(/Ejecutar revisión/)).toBeNull();
        fireEvent.keyDown(document, { key: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
        expect(await menuItem(/^Eliminar alerta:/)).toBeVisible();
    });
});

describe('reglas de invalidación de tesis', () => {
    const thesis = make(900, 'BKNG', {
        ruleType: 'thesis_invalidation', type: 'thesis_invalidation' as Alert['type'],
        name: 'BKNG: invalidación de tesis · margen operativo < 20 %',
        condition: { operator: '<', value: 20 }, targetDescription: 'Margen operativo por debajo de 20 %',
    });

    it('el título es el nombre de la regla, no el fallback «Alerta»', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [thesis] });
        await load();
        // Automática de severidad media: el defecto «accionables» la
        // pliega; se ve en «Todas» (o en su chip de tipo).
        fireEvent.click(screen.getByRole('button', { name: 'Todas' }));
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent('BKNG: invalidación de tesis · margen operativo < 20 %');
        expect(row).not.toHaveTextContent(/BKNG: Alerta/);
    });

    it('al expandir muestra el umbral de invalidación y no «Precio actual: N/D»', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [thesis] });
        await load();
        fireEvent.click(screen.getByRole('button', { name: 'Todas' }));
        fireEvent.click(screen.getByRole('button', { name: /^Ver detalle de / }));
        const row = screen.getByTestId('alert-row');
        expect(row).toHaveTextContent('Umbral de invalidación: < 20');
        expect(row).toHaveTextContent('Margen operativo por debajo de 20 %');
        expect(screen.queryByText(/Precio actual/)).toBeNull();
        expect(screen.queryByText(/N\/D/)).toBeNull();
    });

    it('un chip «Invalidación de tesis» filtra solo esas reglas', async () => {
        api.getUserAlertsResult.mockResolvedValue({ ok: true, alerts: [thesis, make(1, 'AAPL')] });
        await load();
        fireEvent.click(screen.getByRole('button', { name: 'Invalidación de tesis' }));
        expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
        expect(screen.getByTestId('alert-row')).toHaveTextContent('BKNG');
    });
});

describe('recargas tras mutación', () => {
    it('silenciar una regla conserva la búsqueda y el filtro de la lista', async () => {
        await load();
        // La recarga tarda como en red: si desmonta la lista, el estado se pierde.
        api.getUserAlertsResult.mockImplementationOnce(
            () => new Promise((resolve) => setTimeout(() => resolve({ ok: true, alerts: many }), 30)),
        );
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T01' } });
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T01 · 3 alertas');
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T01' }));
        fireEvent.click(await menuItem('Silenciar'));
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Silenciar' }));

        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        await waitFor(() => expect(api.getUserAlertsResult.mock.calls.length).toBeGreaterThanOrEqual(2));
        // La recarga posterior no tumba la lista: búsqueda y contenido se conservan.
        expect(screen.getByLabelText('Buscar por ticker')).toHaveValue('T01');
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T01 · 3 alertas');
    });

    const slowRefetch = () => {
        api.getUserAlertsResult.mockImplementationOnce(
            () => new Promise((resolve) => setTimeout(() => resolve({ ok: true, alerts: many }), 30)),
        );
    };

    it('reactivar una regla conserva la búsqueda y el filtro de la lista', async () => {
        await load();
        slowRefetch();
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T05' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T05' }));
        // Las silenciadas van al final: abrir la fila concreta, no la primera.
        fireEvent.click(screen.getByRole('button', { name: /^Acciones de T05: Precio por encima de 106/ }));
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Reactivar' }));
        await waitFor(() => expect(api.setAlertSnooze).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(screen.getByLabelText('Buscar por ticker')).toHaveValue('T05');
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T05 · 3 alertas');
    });

    it('borrar una regla conserva la búsqueda y el filtro de la lista', async () => {
        await load();
        slowRefetch();
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T01' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T01' }));
        fireEvent.click(await menuItem(/^Eliminar alerta:/));
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        await waitFor(() => expect(api.deleteAlert).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(screen.getByLabelText('Buscar por ticker')).toHaveValue('T01');
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T01 · 3 alertas');
    });

    it('editar una regla conserva la búsqueda y el filtro de la lista', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: true });
        await load();
        slowRefetch();
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T01' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 3 alertas de T01' }));
        fireEvent.click(await menuItem(/^Editar alerta:/));
        const dialog = await screen.findByRole('dialog');
        const submit = within(dialog).getByRole('button', { name: 'Guardar' });
        await waitFor(() => expect(submit).toBeEnabled());
        fireEvent.click(submit);
        await waitFor(() => expect(api.updateAlert).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(screen.getByLabelText('Buscar por ticker')).toHaveValue('T01');
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T01 · 3 alertas');
    });

    it('crear una regla conserva la búsqueda y el filtro de la lista', async () => {
        api.getTelegramStatus.mockResolvedValue({ configured: true });
        api.createAlertResult.mockResolvedValue({ ok: true, alert: make(999, 'XYZ') });
        await load();
        slowRefetch();
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'T01' } });
        fireEvent.click(screen.getByRole('button', { name: 'Nueva alerta' }));
        const dialog = await screen.findByRole('dialog');
        fireEvent.change(within(dialog).getByLabelText('Símbolo'), { target: { value: 'XYZ' } });
        fireEvent.change(within(dialog).getByLabelText('Precio (divisa de la cotización)'), { target: { value: '100' } });
        const submit = within(dialog).getByRole('button', { name: 'Crear alerta' });
        await waitFor(() => expect(submit).toBeEnabled());
        fireEvent.click(submit);
        await waitFor(() => expect(api.createAlertResult).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(screen.getByLabelText('Buscar por ticker')).toHaveValue('T01');
        expect(screen.getByTestId('alert-group')).toHaveTextContent('T01 · 3 alertas');
    });

    it('dos borrados solapados: la recarga lenta y vieja no pisa la lista nueva', async () => {
        const a = make(901, 'AAA');
        const b = make(902, 'BBB');
        let slowFetch!: (value: { ok: true; alerts: Alert[] }) => void;
        api.getUserAlertsResult
            .mockResolvedValueOnce({ ok: true, alerts: [a, b] })
            // Recarga del primer borrado: tarda y trae la lista VIEJA (aún con AAA).
            .mockImplementationOnce(() => new Promise((resolve) => { slowFetch = resolve; }))
            // Recarga del segundo borrado: rápida, ya sin AAA.
            .mockResolvedValue({ ok: true, alerts: [b] });
        render(<AlertsManager />);
        await screen.findByTestId('alerts-summary');
        expect(screen.getAllByTestId('alert-row')).toHaveLength(2);

        fireEvent.click(await menuItem(/^Eliminar alerta:/));
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        await waitFor(() => expect(api.getUserAlertsResult).toHaveBeenCalledTimes(2));

        // Segundo borrado (BBB) mientras la primera recarga sigue en vuelo.
        const toggles = await screen.findAllByRole('button', { name: /^Acciones de / });
        fireEvent.click(toggles[1]);
        fireEvent.click(await screen.findByRole('menuitem', { name: /^Eliminar alerta:/ }));
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        await waitFor(() => expect(api.getUserAlertsResult).toHaveBeenCalledTimes(3));
        await waitFor(() => expect(screen.getAllByTestId('alert-row')).toHaveLength(1));

        // Llega tarde la recarga del primer borrado, con la lista vieja: se descarta.
        await act(async () => { slowFetch({ ok: true, alerts: [a, b] }); });
        expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
        expect(screen.getByTestId('alert-row')).toHaveTextContent('BBB');
    });
});
