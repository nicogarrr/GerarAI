import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import PortfolioMoves from '@/components/portfolio/PortfolioMoves';
import { LocaleProvider } from '@/lib/i18n/client';
import type { PortfolioMoveItem, PortfolioMovesDigest } from '@/lib/actions/portfolio.actions';

const current: PortfolioMoveItem = {
    ticker: 'AAPL', quantity: '10', date: '2026-12-04', status: 'disponible', related_news: [],
    adjusted_close: '101.25', previous_adjusted_close: '100', previous_date: '2026-12-03', price_change_pct: 1.25,
    price_source: 'yfinance', previous_price_source: 'yfinance',
};
const digest = (over: Partial<PortfolioMovesDigest> = {}): PortfolioMovesDigest => ({ status: 'disponible', coverage: 'completa', date: current.date, items: [current], ...over });
function view(value: PortfolioMovesDigest | null, error: string | null = null) {
    return <LocaleProvider locale="en"><PortfolioMoves digest={value} error={error} /></LocaleProvider>;
}

describe('PortfolioMoves', () => {
    it('distinguishes no digest, no long positions at sampling, and read failure', () => {
        const v = render(view(digest({ status: 'sin datos', date: null, coverage: 'sin datos', items: [] })));
        expect(screen.getByText(/No portfolio moves digest has been generated/)).toBeVisible();
        v.rerender(view(digest({ coverage: 'sin posiciones', items: [] })));
        expect(screen.getByText(/No long positions in this digest/)).toBeVisible();
        v.rerender(view(null, 'Could not read digest'));
        expect(screen.getByRole('status')).toHaveTextContent('Could not read digest');
        expect(screen.queryByText(/No long positions/)).not.toBeInTheDocument();
    });

    it('keeps an old digest dated, with adjusted closes and UTC-dated non-causal news', () => {
        const news = { id: 1, title: 'Filing coverage', source: 'publisher.test', connector: 'gdelt', published_at: '2026-12-04T00:10:00+00:00' };
        render(view(digest({ status: 'obsoleto', items: [{ ...current, related_news: [
            { ...news, url: 'https://publisher.test/filing' },
            { ...news, id: 2, title: 'Unlinked headline', url: 'http://elsewhere.test/filing' },
        ] }] })));
        expect(screen.getByRole('status')).toHaveTextContent('Outdated digest');
        expect(screen.getByText('+1.25%')).toBeVisible();
        expect(screen.getByText(/Adjusted closes: Dec 3, 2026 \(100\) to Dec 4, 2026 \(101.25\).*Yahoo Finance/)).toBeVisible();
        expect(screen.getAllByText('publisher.test · GDELT · Dec 4, 2026')).toHaveLength(2);
        expect(screen.getByRole('link', { name: 'Filing coverage' })).toHaveAttribute('href', 'https://publisher.test/filing');
        expect(screen.queryByRole('link', { name: 'Unlinked headline' })).not.toBeInTheDocument();
        const more = screen.getByRole('button', { name: 'More information: Market moves by session' });
        expect(more).toHaveAttribute('aria-expanded', 'false');
        fireEvent.click(more);
        expect(more).toHaveAttribute('aria-expanded', 'true');
        const panel = document.getElementById(more.getAttribute('aria-controls')!);
        expect(panel).toBeVisible();
        expect(within(panel!).getByText(
            'The digest covers long positions held when it was generated, not historical holdings. Changes are based on adjusted closes, not position profit or loss. Related news does not establish a cause.'
        )).toBeVisible();
    });

    it('does not render fake zero prices or stale numeric fields under a gap', () => {
        render(view(digest({ coverage: 'parcial', items: [
            { ...current, ticker: 'GAP', status: 'hueco de sesión', price_change_pct: 95, missing_sessions: ['2026-12-03'] },
            { ...current, ticker: 'ZERO', price_change_pct: 0, adjusted_close: ' ' },
            { ...current, ticker: 'AAPL', price_change_pct: -2 },
            { ...current, ticker: 'AAPL', price_change_pct: -2 },
        ] })));
        expect(screen.getByText('0.00%')).toBeVisible();
        expect(screen.queryByText(/95\.00%/)).not.toBeInTheDocument();
        expect(screen.getByText(/Dec 3, 2026\. No one-session return/)).toBeVisible();
        expect(screen.getAllByText(/Adjusted closes:/)).toHaveLength(1);
        expect(screen.getAllByRole('link').map((link) => link.textContent)).toEqual(['AAPL', 'ZERO', 'GAP']);
    });
});
