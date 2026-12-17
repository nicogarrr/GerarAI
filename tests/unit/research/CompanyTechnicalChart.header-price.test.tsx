import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
// Canvas geometry is covered in the browser, not in jsdom.
vi.mock('lightweight-charts', () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } }));
const { loadChartEngine } = vi.hoisted(() => ({ loadChartEngine: vi.fn(async () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } })) }));
vi.mock('@/components/research/technical-chart-chunks', () => ({ loadChartEngine, CHART_LOAD_LIMIT_MS: 15_000 }));

// Serie diaria hasta el 16-dic (cierre 105, Finnhub); la cabecera trae
// la sesión del 17-dic de Yahoo: antes eran dos cifras sin sesión.
const history = Array.from({ length: 30 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 10, 17 + i)).toISOString().slice(0, 10),
    open: 90 + i / 2, high: 92 + i / 2, low: 89 + i / 2,
    close: i === 29 ? 105 : 91 + i / 2, volume: null,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'ASTS', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD',
    history, historyCurrency: 'USD', historySource: 'Finnhub', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};
const headerQuote: ExtendedQuote = {
    ticker: 'ASTS', listing_symbol: 'ASTS', status: 'available', currency: 'USD',
    source: 'Yahoo Finance', session: 'regular', price_session: 'regular',
    trading_date: '2026-12-17',
    timestamp: Date.parse('2026-12-17T18:39:00Z') / 1000,
    fetched_at: Date.parse('2026-12-17T18:39:03Z') / 1000,
    price: 108.5, change: 3.5, change_percent: 3.33,
    open: 106, high: 109, low: 105.5, metrics_session: '2026-12-17',
};

describe('precio del gráfico reconciliado con la cabecera', () => {
    it('en sesión regular el gráfico enseña la misma cifra, hora, sesión y fuentes que la cabecera', () => {
        render(<CompanyTechnicalChart snapshot={snapshot} headerQuote={headerQuote} />);
        const chart = screen.getByTestId('company-technical-chart');
        expect(chart).toHaveTextContent('108,50');
        const label = screen.getByTestId('chart-price-session');
        expect(label).toHaveTextContent('Mercado abierto');
        expect(label).toHaveTextContent('19:39');
        expect(label).toHaveTextContent('Yahoo Finance');
        expect(label).toHaveTextContent('serie de velas Finnhub');
        expect(screen.queryByTestId('chart-header-print')).not.toBeInTheDocument();
    });

    it.each(['es', 'en'] as const)('mantiene la línea pero no habilita velas con apertura y sin extremos (%s)', (locale) => {
        const t = createTranslator(locale);
        render(<LocaleProvider locale={locale}><CompanyTechnicalChart snapshot={snapshot} defaultChartType="candles"
            headerQuote={{ ...headerQuote, high: null, low: null }} /></LocaleProvider>);
        expect(screen.getByTestId('company-technical-chart')).toHaveTextContent(locale === 'es' ? '108,50' : '108.50');
        expect(screen.getByRole('button', { name: t('research.chart.candlesMode') })).toBeDisabled();
        expect(screen.getByRole('button', { name: t('research.chart.lineMode') })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByText(t('research.chart.candlesUnavailable'))).toBeVisible();
    });

    it('en premercado no pisa el cierre diario y declara las dos cifras con su sesión', () => {
        render(<CompanyTechnicalChart snapshot={snapshot} headerQuote={{
            ...headerQuote, session: 'pre', price_session: 'pre', price: 107.25,
            timestamp: Date.parse('2026-12-17T13:00:00Z') / 1000,
        }} />);
        const label = screen.getByTestId('chart-price-session');
        expect(label).toHaveTextContent('Último cierre del gráfico');
        expect(label).toHaveTextContent('16 dic');
        expect(label).toHaveTextContent('serie de velas Finnhub');
        const print = screen.getByTestId('chart-header-print');
        expect(print).toHaveTextContent('Premercado');
        expect(print).toHaveTextContent('107,25');
        expect(print).toHaveTextContent('Yahoo Finance');
    });

    it('sin cotización de cabecera rotula el último cierre con fecha y serie', () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        const label = screen.getByTestId('chart-price-session');
        expect(label).toHaveTextContent('Último cierre del gráfico');
        expect(label).toHaveTextContent('16 dic');
        expect(label).toHaveTextContent('serie de velas Finnhub');
        expect(screen.queryByTestId('chart-header-print')).not.toBeInTheDocument();
    });
});
