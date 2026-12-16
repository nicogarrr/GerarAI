import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { ManualDemoPanel, type ManualDemoPanelProps } from '@/components/paper-trading/ManualDemoPanel';
import type { DemoPositionView, DemoStateView } from '@/components/paper-trading/submit';
import type { DemoValuation } from '@/lib/market/demo-valuation';
import { createFormatters } from '@/lib/format';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => <input aria-label="Search" /> }));

const position: DemoPositionView = { instrumentKey: 'A:MSFT', name: 'Microsoft', kind: 'accion', currency: 'USD', quantity: 2, avgCost: 100, realizedPnl: 0, optionExpiry: null, optionBadge: null };
const account: DemoStateView = { cashEUR: 1000, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [position], violations: [], notices: [] };
const valuation: DemoValuation = { rows: [{ ...position, status: 'valorada', price: 120, marketValue: 240, unrealizedPnl: 40, unrealizedPct: 20, currencyBasis: 'finnhub-listado', quoteLabel: 'Fixture quote', note: null }], totals: [{ currency: 'USD', marketValue: 240, unrealizedPnl: 40, costBasis: 200, valuedPositions: 1 }], coverage: { valued: 1, total: 1 } };

function setup(overrides: Partial<ManualDemoPanelProps> = {}) {
    const props: ManualDemoPanelProps = { account, ledger: [], submitFill: vi.fn(), submitFx: vi.fn(), ...overrides };
    const view = render(<LocaleProvider locale="en"><ManualDemoPanel {...props} /></LocaleProvider>);
    const tab = async (name: string) => { await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0, ctrlKey: false }); }); };
    return { ...view, tab };
}

beforeEach(() => {
    window.history.replaceState(null, '', '/paper-trading');
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
});
afterEach(() => { vi.unstubAllGlobals(); });

const NOT_WIRED = /Could not load the demo account/;

describe('ManualDemoPanel: la degradación sin cuenta no finge que el ticket funciona', () => {
    it('sin cuenta: aviso visible en Operar y sin resumen de saldos', async () => {
        setup({ account: null });
        expect(screen.getByText(NOT_WIRED)).toBeTruthy();
        // Sin cuenta no hay AccountSummary: la región de saldo no existe.
        expect(screen.queryByRole('region', { name: 'Demo account balance' })).toBeNull();
    });

    it('sin cuenta: el aviso también está en Divisas, no solo en la primera pestaña', async () => {
        const ui = setup({ account: null });
        await ui.tab('Currencies');
        expect(screen.getByRole('alert')).toHaveTextContent(NOT_WIRED);
        expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled();
    });

    it('con cuenta no hay aviso y el resumen pinta los saldos reales', () => {
        setup();
        expect(screen.queryByText(NOT_WIRED)).toBeNull();
        expect(screen.getByRole('tablist', { name: 'My demo account' })).toBeVisible();
        const region = screen.getByRole('region', { name: 'Demo account balance' });
        // Las cifras reales, no solo la región: 1000 EUR y 500 USD de la cuenta.
        const fmt = createFormatters('en');
        expect(within(region).getByText(fmt.formatMoney(1000, 'EUR'))).toBeTruthy();
        expect(within(region).getByText(fmt.formatMoney(500, 'USD'))).toBeTruthy();
    });
});

describe('ManualDemoPanel: secciones condicionadas a su wiring', () => {
    it('sin submitSplit no hay panel de splits', async () => {
        const ui = setup();
        await ui.tab('Currencies');
        expect(screen.queryByText('Stock split')).toBeNull();
    });

    it('con submitSplit el panel de splits aparece en Divisas', async () => {
        const ui = setup({ submitSplit: vi.fn() });
        await ui.tab('Currencies');
        expect(screen.getByText('Stock split')).toBeTruthy();
    });

    it('con valoración activa la pestaña Posiciones pinta el resumen de valoración', async () => {
        const ui = setup({ valuation, valuationAsOf: Date.UTC(2026, 0, 1) });
        await ui.tab('Positions');
        expect(screen.getAllByText(/Valued 1 of 1/).length).toBeGreaterThan(0);
    });
});
