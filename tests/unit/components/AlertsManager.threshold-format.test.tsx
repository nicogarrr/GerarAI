import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    createAlert: vi.fn(), createAlertResult: vi.fn(async () => ({ ok: true, alert: {} })), deleteAlert: vi.fn(),
    getUserAlertsResult: vi.fn(async () => ({
        ok: true,
        alerts: [
            { _id: 'a1', symbol: 'MSFT', type: 'price_change', condition: { operator: '>', value: 12.5 }, isActive: true, createdAt: '2026-10-01T10:00:00Z', updatedAt: '2026-10-01T10:00:00Z', channels: ['in_app'], triggerCount: 0 },
            { _id: 'a2', symbol: 'AAPL', type: 'price_above', condition: { operator: '>', value: 1522.6 }, isActive: true, createdAt: '2026-10-01T10:00:00Z', updatedAt: '2026-10-01T10:00:00Z', channels: ['in_app'], triggerCount: 0 },
        ],
    })),
    getAlertTickerQuote: vi.fn(async () => null),
    getRecentTriggeredAlerts: vi.fn(async () => []),
}));
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: vi.fn(async () => null) }));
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
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Símbolo" /> }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';
import AlertsManager from '@/components/alerts/AlertsManager';

describe('etiquetas de alerta en es-ES', () => {
    it('el % de cambio de precio usa coma decimal (no el valor en crudo)', async () => {
        render(<AlertsManager />);
        expect(await screen.findByText('MSFT: Variación superior al 12,5 %')).toBeInTheDocument();
        expect(document.body.textContent).not.toContain('12.5%');
    });

    it('el umbral de precio agrupa miles y decimal con coma', async () => {
        render(<AlertsManager />);
        expect(await screen.findByText(/1\.522,6/)).toBeInTheDocument();
    });
});

// A25: la advertencia pertenece al formulario, no a cada fila de la lista.
describe.each(['es', 'en'] as const)('divisa del umbral (%s)', (locale) => {
    const ti = createTranslator(locale);
    const note = ti('alerts.form.thresholdNote');

    async function openForm(target: 'create' | 'AAPL' | 'MSFT') {
        render(<LocaleProvider locale={locale}><AlertsManager /></LocaleProvider>);
        const list = await screen.findByTestId('alert-list');
        expect(list).not.toHaveTextContent(/[$€£]|USD/);
        expect(screen.queryByText(note)).toBeNull();

        if (target === 'create') {
            fireEvent.click(screen.getByRole('button', { name: ti('alerts.new') }));
        } else {
            const label = within(list).getByText(new RegExp(`^${target}:`)).textContent!;
            fireEvent.click(within(list).getByRole('button', { name: ti('alerts.view.menuAria', { label }) }));
            fireEvent.click(screen.getByRole('menuitem', { name: ti('alerts.list.editAria', { label }) }));
        }
        return within(await screen.findByRole('dialog'));
    }

    it.each(['create', 'AAPL'] as const)('explica una sola vez que el precio se guarda sin divisa (%s)', async (target) => {
        const form = await openForm(target);
        expect(form.getByRole('textbox', { name: ti('alerts.form.valuePrice') })).toBeVisible();
        expect(form.getByText(note)).toBeVisible();
        expect(screen.getAllByText(note)).toHaveLength(1);
    });

    it('al editar una variación no la presenta como un precio', async () => {
        const form = await openForm('MSFT');
        expect(form.getByRole('textbox', { name: ti('alerts.form.valuePercent') })).toBeVisible();
        expect(form.queryByText(note)).toBeNull();
    });
});
