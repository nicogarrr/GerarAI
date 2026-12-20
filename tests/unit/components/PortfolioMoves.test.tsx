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
function view(value: PortfolioMovesDigest | null, error: string | null = null, locale: 'en' | 'es' = 'en') {
    return <LocaleProvider locale={locale}><PortfolioMoves digest={value} error={error} /></LocaleProvider>;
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

const thesisReview: NonNullable<PortfolioMovesDigest['thesis_review']> = {
    window_start: '2026-09-28T05:15:00+00:00', window_end: '2026-10-05T05:15:00+00:00', window_days: 7,
    has_more: false, scan_limited: false,
    items: [{
        alert_id: 12, ticker: 'TSTUS', triggered_at: '2026-10-04T12:00:00+00:00',
        reason: 'official_filing_threshold_crossed', metric: 'roic', observed: 0.06, operator: '<',
        threshold: 0.08, unit: 'ratio', period: 'FY2026',
        source: { url: 'https://www.sec.gov/Archives/edgar/data/1/report.htm', type: 'SEC', published_at: '2026-10-04T10:00:00+00:00' },
    }],
};

describe('private portfolio thesis review', () => {
    it('keeps the Friday close separate from the Monday review and the exact official source', () => {
        render(view(digest({ date: '2026-10-02', status: 'obsoleto', thesis_review: thesisReview })));
        expect(screen.getByText(/Session dated Oct 2, 2026/)).toBeVisible();
        expect(screen.getByText(/past 7 days through Oct 5, 2026/)).toBeVisible();
        expect(screen.getByText('Threshold crossed: ROIC, 6.00% < 8.00%.')).toBeVisible();
        expect(screen.getByText(/Detected: Oct 4, 2026, 12:00 PM/)).toBeVisible();
        expect(screen.getByText(/Document published: Oct 4, 2026, 10:00 AM/)).toBeVisible();
        const link = screen.getByRole('link', { name: 'View official filing for TSTUS' });
        expect(link).toHaveAttribute('href', thesisReview.items[0].source.url);
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    });

    it('does not turn missing price data or an older payload into a no-thesis-activity claim', () => {
        const base = digest({ date: null, status: 'sin datos', items: [] });
        const v = render(view(base));
        expect(screen.queryByRole('heading', { name: 'Theses to review' })).not.toBeInTheDocument();
        v.rerender(view({ ...base, thesis_review: { ...thesisReview, items: [] } }));
        expect(screen.getByText(/No pending breaches with a verifiable source were found in this window/)).toBeVisible();
        expect(screen.getByText(/No portfolio moves digest/)).toBeVisible();
        v.rerender(view({ ...base, thesis_review: { ...thesisReview, items: [], scan_limited: true } }));
        expect(screen.getByText(/Partial search: no verifiable breaches were found among the alerts checked/)).toBeVisible();
        expect(screen.queryByText(/No pending breaches with a verifiable source were found in this window/)).not.toBeInTheDocument();
        expect(screen.queryByText(/This view shows up to three alerts/)).not.toBeInTheDocument();
        v.rerender(view({ ...base, thesis_review: { ...thesisReview, has_more: true } }));
        expect(screen.getByText(/This view shows up to three alerts/)).toBeVisible();
        expect(screen.queryByText(/Partial search:/)).not.toBeInTheDocument();
    });

    it.each(['es', 'en'] as const)('preserves strict inequality and non-percentage inequality near the rounding limit in %s', (locale) => {
        const roic = { ...thesisReview.items[0], observed: 0.079999 };
        const dollars = { ...roic, alert_id: 13, metric: 'cash_flow', unit: 'USD', observed: 1000000.1, threshold: 1000000.2, operator: '!=' as const };
        render(view(digest({ thesis_review: { ...thesisReview, items: [roic, dollars] } }), null, locale));
        expect(screen.getByText(locale === 'es' ? /ROIC, 7,9999 % < 8 %/ : /ROIC, 7\.9999% < 8%/)).toBeVisible();
        expect(screen.getByText(locale === 'es' ? /1\.000\.000,1 USD != 1\.000\.000,2 USD/ : /1,000,000\.1 USD != 1,000,000\.2 USD/)).toBeVisible();
    });

    it('does not print a false comparison when numeric precision has already been lost in the payload', () => {
        const row = { ...thesisReview.items[0], observed: 0.08, threshold: 0.08 };
        render(view(digest({ thesis_review: { ...thesisReview, items: [row] } })));
        expect(screen.getByText(/The available figures cannot show the comparison precisely/)).toBeVisible();
        expect(screen.queryByText(/8\.00% < 8\.00%/)).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'View official filing for TSTUS' })).toHaveAttribute('href', row.source.url);
    });

});
