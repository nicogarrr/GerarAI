import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PortfolioWhatIfPage from '@/app/(root)/portfolio/what-if/page';
import { LocaleProvider } from '@/lib/i18n/client';
import { AppError } from '@/lib/types/errors';

const mocks = vi.hoisted(() => ({ summary: vi.fn(), scenario: vi.fn(), trade: vi.fn() }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: 'en' }) }),
    headers: async () => new Headers({ 'accept-language': 'en-US' }),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'test' }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    getPortfolioSummary: mocks.summary,
    simulatePortfolioWhatIf: mocks.trade,
    simulatePortfolioWhatIfScenario: mocks.scenario,
}));
vi.mock('@/components/system/BackendOffline', () => ({
    default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Retry</a>,
}));

const holdings = [
    { symbol: 'AAA', nativeCurrency: 'USD', currentPrice: 10, quantity: 1 },
    { symbol: 'BBB', nativeCurrency: 'EUR', currentPrice: null, quantity: 1 },
];
const show = async () => render(<LocaleProvider locale="en">{await PortfolioWhatIfPage()}</LocaleProvider>);

beforeEach(() => {
    vi.clearAllMocks();
    mocks.summary.mockResolvedValue({ holdings, baseCurrency: 'USD' });
    window.matchMedia = ((media: string) => ({
        matches: true, media, addEventListener: vi.fn(), removeEventListener: vi.fn(),
        addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: () => false, onchange: null,
    })) as typeof window.matchMedia;
});

describe('What-If page (English)', () => {
    it('passes the account currency, validates percentage points and never auto-runs', async () => {
        await show();
        expect(screen.getByRole('heading', { level: 2, name: 'Try a move' })).toBeVisible();
        expect(mocks.scenario).not.toHaveBeenCalled();
        expect(mocks.trade).not.toHaveBeenCalled();
        expect(screen.getByRole('combobox', { name: 'Currency that moves' })).toHaveValue('EUR');
        fireEvent.change(screen.getByRole('combobox', { name: 'Scenario' }), { target: { value: 'rates' } });
        fireEvent.change(screen.getByRole('textbox', { name: /Shock/ }), { target: { value: '11' } });
        fireEvent.click(screen.getByRole('button', { name: 'Try scenario' }));
        expect(screen.getByRole('alert')).toHaveTextContent(/10 percentage points/);
        fireEvent.change(screen.getByRole('combobox', { name: 'Scenario' }), { target: { value: 'currency' } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(mocks.scenario).not.toHaveBeenCalled();
    });

    it('keeps trade and scenario errors separate on the same page', async () => {
        await show();
        const qty = screen.getByRole('textbox', { name: 'Quantity' });
        const shock = screen.getByRole('textbox', { name: 'Shock (%)' });
        fireEvent.change(qty, { target: { value: '0' } });
        fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
        expect(qty).toHaveFocus();
        fireEvent.change(shock, { target: { value: '0' } });
        fireEvent.click(screen.getByRole('button', { name: 'Try scenario' }));
        expect(shock).toHaveFocus();
        expect(shock).toHaveAccessibleDescription(/nonzero change/);
        expect(qty).toHaveAccessibleDescription(/positive quantity/);
        fireEvent.change(screen.getByRole('combobox', { name: 'Scenario' }), { target: { value: 'rates' } });
        expect(shock).not.toHaveAttribute('aria-invalid');
        expect(shock).toHaveAccessibleName('Shock (percentage points)');
        expect(shock).toHaveAccessibleDescription(/rate sensitivity/);
        expect(qty).toHaveAccessibleDescription(/positive quantity/);
        expect(mocks.trade).not.toHaveBeenCalled();
        expect(mocks.scenario).not.toHaveBeenCalled();
    });

    it('distinguishes an empty portfolio from an unavailable service', async () => {
        mocks.summary.mockResolvedValueOnce({ holdings: [], baseCurrency: 'USD' });
        await show();
        expect(screen.getByText('You have no positions to simulate yet.')).toBeVisible();
        expect(screen.getAllByRole('heading', { name: /What if/ })).toHaveLength(1);
        expect(screen.queryByRole('button', { name: 'Try scenario' })).not.toBeInTheDocument();
    });

    it('provides a retry link on backend failure', async () => {
        mocks.summary.mockRejectedValueOnce(new AppError('offline', 'EXTERNAL_API_ERROR'));
        await show();
        expect(screen.getByRole('link', { name: 'Retry' })).toHaveAttribute('href', '/portfolio/what-if');
    });
});
