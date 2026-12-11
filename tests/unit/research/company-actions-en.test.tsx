import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import type { PortfolioHolding } from '@/lib/actions/portfolio.actions';

const mocks = vi.hoisted(() => ({ create: vi.fn(), success: vi.fn(), error: vi.fn(), info: vi.fn() }));
vi.mock('@/lib/actions/alerts.actions', () => ({ createAlertResult: mocks.create }));
vi.mock('sonner', () => ({ toast: { success: mocks.success, error: mocks.error, info: mocks.info } }));

import CompanyActionsMenu from '@/components/research/CompanyActionsMenu';
import { CompanyPositionPanel } from '@/components/research/CompanyPositionPanel';
import QuickAlertPopoverBody from '@/components/research/QuickAlertPopoverBody';

vi.mock('@/components/research/GuideBrainButton', () => ({ GuideBrainButton: () => null }));
vi.mock('@/components/research/DecisionJournalEntryLink', () => ({ DecisionJournalEntryLink: () => null }));

const holding = (over: Partial<PortfolioHolding> = {}): PortfolioHolding => ({
    symbol: 'TEST', quantity: 10, avgPrice: 100, costReviewMessage: null, currentPrice: 150,
    valuationHold: null, value: 1350, cost: 900, gain: 450, gainPercent: 50, nativeCurrency: 'USD',
    baseCurrency: 'EUR', fxMissing: false, nativeGain: 500, nativeCost: 1000, valueMissing: false,
    firstBuyDate: '2025-01-01', holdingDays: 300, fiscalBucket: 'corto_plazo', ...over,
});

beforeEach(() => { vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

describe('company page actions in English', () => {
    it('more-actions menu', () => {
        render(<LocaleProvider locale="en"><CompanyActionsMenu ticker="MSFT" changeCount={3} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
        expect(screen.getByRole('link', { name: 'What changed (3)' })).toHaveAttribute('href', '/research/MSFT?view=fuentes#cambios');
        for (const name of ['Financial terminal', 'Driver assumptions', 'Management credibility', 'Dilution and buybacks', 'Public short reports', 'Dividends and splits']) {
            expect(screen.getByRole('link', { name })).toBeInTheDocument();
        }
        expect(screen.getByText('Deep analysis')).toBeInTheDocument();
        expect(screen.queryByText(/Qué ha cambiado|Cortos públicos/)).toBeNull();
    });

    it('position panel with English labels and numbers', () => {
        render(<CompanyPositionPanel context={{ status: 'held', holding: holding(), weightPercent: 39.7, positionsAsOf: '2026-10-27' }} locale="en" />);
        expect(screen.getByRole('heading', { name: 'Your position' })).toBeVisible();
        expect(screen.getByText('Unrealized gain').parentElement).toHaveTextContent('€450.00 (+50.0%)');
        expect(screen.getByText('Unrealized gain').parentElement).toHaveTextContent('$500.00 in USD');
        expect(screen.getByText('of positions with a value')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Record a buy or sell' })).toBeInTheDocument();
        expect(screen.queryByText(/Plusvalía|Tu posición/)).toBeNull();
    });

    it('position panel warnings and N/A in English', () => {
        render(<CompanyPositionPanel context={{ status: 'held', holding: holding({ avgPrice: 0, cost: 0 }), weightPercent: null, positionsAsOf: null }} locale="en" />);
        expect(screen.getByText('Purchase cost unknown. The gain can’t be calculated.')).toBeInTheDocument();
        expect(screen.getByText('Weight').parentElement).toHaveTextContent('N/A');
    });

    it('quick alert: type list, validation and created toast', async () => {
        mocks.create.mockResolvedValue({ ok: true });
        render(<LocaleProvider locale="en"><QuickAlertPopoverBody ticker="MSFT" /></LocaleProvider>);
        expect(screen.getByRole('combobox', { name: 'Alert type' })).toHaveTextContent('Price above');
        const input = screen.getByRole('textbox', { name: 'Target price' });
        expect(input).toHaveAttribute('placeholder', 'Target price');
        expect(input).toHaveAccessibleDescription(/Only the number is saved, without a currency/);
        expect(screen.getByRole('link', { name: 'View alerts' })).toHaveAttribute('href', '/alerts');
        await waitFor(() => expect(screen.getByRole('button', { name: '+ Alert' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: '+ Alert' }));
        expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid target price');
        expect(mocks.error).not.toHaveBeenCalled();
        fireEvent.change(input, { target: { value: '1,234.5' } });
        fireEvent.click(screen.getByRole('button', { name: '+ Alert' }));
        await waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Alert created: MSFT price above 1,234.5'));
    });

    function renderQuickAlert() {
        render(<LocaleProvider locale="en"><QuickAlertPopoverBody ticker="MSFT" /></LocaleProvider>);
        return {
            input: screen.getByRole('textbox', { name: 'Target price' }),
            button: screen.getByRole('button', { name: '+ Alert' }),
        };
    }

    it.each(['', '0', '-1', 'abc'])('quick alert rejects invalid threshold %j before calling the action', async (value) => {
        mocks.create.mockResolvedValue({ ok: true });
        const { input, button } = renderQuickAlert();
        await waitFor(() => expect(button).toBeEnabled());
        fireEvent.change(input, { target: { value } });
        fireEvent.click(button);
        expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid target price');
        expect(mocks.error).not.toHaveBeenCalled();
        expect(mocks.create).not.toHaveBeenCalled();
    });

    it('quick alert percentage shortcut is explicit rises-only in English', async () => {
        mocks.create.mockResolvedValue({ ok: true });
        render(<LocaleProvider locale="en"><QuickAlertPopoverBody ticker="MSFT" /></LocaleProvider>);
        fireEvent.keyDown(screen.getByRole('combobox', { name: 'Alert type' }), { key: 'ArrowDown' });
        fireEvent.click(await screen.findByRole('option', { name: 'Price rise %' }));
        const input = screen.getByRole('textbox', { name: 'Target rise in percent (rises only)' });
        expect(input).toHaveAttribute('placeholder', 'Target rise %');
        expect(input).toHaveAccessibleDescription(/Rises only: it notifies you when the rise exceeds this percentage/);
        expect(input).toHaveAccessibleDescription(/For drops, create the alert from Alerts/);
        const button = screen.getByRole('button', { name: '+ Alert' });
        await waitFor(() => expect(button).toBeEnabled());
        fireEvent.click(button);
        expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid target rise');
        expect(mocks.error).not.toHaveBeenCalled();
        expect(mocks.create).not.toHaveBeenCalled();
        fireEvent.change(input, { target: { value: '5' } });
        fireEvent.click(button);
        await waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Alert created: MSFT rises more than 5%'));
        expect(mocks.create).toHaveBeenCalledWith({ symbol: 'MSFT', type: 'price_change', condition: { operator: '>', value: 5 } });
    });

    it('quick alert shows a duplicate as a persistent notice plus an info toast, never a false success', async () => {
        const message = 'You already have this alert set up.';
        mocks.create.mockResolvedValue({ ok: false, cause: 'duplicate', message });
        const { input, button } = renderQuickAlert();
        await waitFor(() => expect(button).toBeEnabled());
        fireEvent.change(input, { target: { value: '42' } });
        fireEvent.click(button);
        await waitFor(() => expect(mocks.info).toHaveBeenCalledWith(message));
        expect(screen.getByRole('alert')).toHaveTextContent(message);
        expect(mocks.error).not.toHaveBeenCalled();
        expect(mocks.success).not.toHaveBeenCalled();
        expect(input).toHaveValue('42');
    });

    it('quick alert shows the backend validation reason inline only (no toast), without a false success', async () => {
        const message = 'That target is outside the allowed range.';
        mocks.create.mockResolvedValue({ ok: false, cause: 'validation', message });
        const { input, button } = renderQuickAlert();
        await waitFor(() => expect(button).toBeEnabled());
        fireEvent.change(input, { target: { value: '42' } });
        fireEvent.click(button);
        expect(await screen.findByRole('alert')).toHaveTextContent(message);
        expect(mocks.error).not.toHaveBeenCalled();
        expect(mocks.info).not.toHaveBeenCalled();
        expect(mocks.success).not.toHaveBeenCalled();
        expect(input).toHaveValue('42');
    });

    it('quick alert confirms exactly the saved threshold without assigning a currency', async () => {
        mocks.create.mockResolvedValue({ ok: true });
        const { input, button } = renderQuickAlert();
        await waitFor(() => expect(button).toBeEnabled());
        fireEvent.change(input, { target: { value: '12.5' } });
        fireEvent.click(button);
        await waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Alert created: MSFT price above 12.5'));
        expect(mocks.create).toHaveBeenCalledWith({
            symbol: 'MSFT', type: 'price_above', condition: { operator: '>', value: 12.5 },
        });
        expect(input).toHaveValue('');
    });
});
