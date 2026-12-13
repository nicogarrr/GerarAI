import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PaperTradeView } from '@/lib/actions/paper-trading.actions';

const mocks = vi.hoisted(() => ({ params: new URLSearchParams(), company: vi.fn(), book: vi.fn(), feed: vi.fn(), close: vi.fn() }));
vi.mock('next/navigation', () => ({ useSearchParams: () => mocks.params }));
vi.mock('@/lib/actions/paper-trading.actions', () => ({
    getCompanyPaperTrades: mocks.company, getPaperTrading: mocks.book, feedPaperProposalsNow: mocks.feed, closePaperProposal: mocks.close,
}));
import PaperTradingView from '@/components/proPicks/PaperTradingView';

function trade(ticker: string, currency: string | null, id = 1): PaperTradeView {
    return {
        id, ticker, currency, direction: 'long', horizon: 'short', thesis: 'Ejemplo', conviction: '0.5',
        proposed_entry: '100', stop: '90', target: '120', inference_basis: '', status: 'open', quantity: '3',
        created_at: '2026-01-31T10:00:00Z', entry_price: '101', exit_price: null, mark_price: '110', mark_at: null,
        entry_at: null, exit_at: null, realized_pnl: null, unrealized_pnl: '27', unrealized_pnl_net: '25.5', close_reason: null,
        thesis_version_id: null,
    };
}

beforeEach(() => {
    vi.resetAllMocks();
    mocks.params = new URLSearchParams('tab=paper&ticker=foo.mc');
    mocks.book.mockResolvedValue({ trades: [trade('OTHER', 'USD')], score: { groups: [] } });
});

describe('Ficha → simulaciones de la empresa', () => {
    it('solo lee el ticker, respeta la divisa del registro y no mezcla el libro global ni controles de ejecución', async () => {
        mocks.company.mockResolvedValue({ trades: [trade('OTHER', 'USD'), trade('FOO.MC', 'EUR', 2)] });
        render(<PaperTradingView />);
        const article = await screen.findByRole('article', { name: 'Propuesta simulada FOO.MC' });
        expect(mocks.company).toHaveBeenCalledExactlyOnceWith('FOO.MC');
        expect(mocks.book).not.toHaveBeenCalled();
        expect(article).toHaveTextContent('Operación simulada sin capital real');
        expect(article).toHaveTextContent('27 EUR');
        expect(article).toHaveTextContent('25,5 EUR');
        expect(screen.queryByText(/OTHER|USD/)).not.toBeInTheDocument();
        expect(within(article).queryByRole('button')).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Volver a la ficha de FOO.MC' })).toHaveAttribute('href', '/research/FOO.MC?view=fuentes#paper-trading');
        expect(screen.getByRole('link', { name: /Ver todas las propuestas/ })).toHaveAttribute('href', '/propicks?tab=paper');
        expect(mocks.feed).not.toHaveBeenCalled();
        expect(mocks.close).not.toHaveBeenCalled();
    });

    it('sin coincidencias no invita a generar un lote ni enseña las de otros', async () => {
        mocks.company.mockResolvedValue({ trades: [trade('OTHER', 'USD')] });
        render(<PaperTradingView />);
        expect(await screen.findByText('No hay propuestas simuladas para FOO.MC.')).toBeVisible();
        expect(screen.queryByRole('article')).not.toBeInTheDocument();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(mocks.book).not.toHaveBeenCalled();
    });

    it('al fallar conserva el retorno y reintenta solo esta empresa', async () => {
        mocks.company.mockResolvedValueOnce({ trades: [], error: 'Fallo' }).mockResolvedValueOnce({ trades: [trade('FOO.MC', 'EUR')] });
        render(<PaperTradingView />);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar');
        expect(screen.getByRole('link', { name: /Volver a la ficha/ })).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByRole('article')).toHaveTextContent('FOO.MC');
        expect(mocks.company.mock.calls).toEqual([['FOO.MC'], ['FOO.MC']]);
        expect(mocks.book).not.toHaveBeenCalled();
    });

    it('al cambiar de ticker no filtra respuestas tardías de la anterior ni convierte peniques a libras', async () => {
        let finish!: (value: { trades: PaperTradeView[] }) => void;
        mocks.company.mockReturnValueOnce(new Promise(resolve => { finish = resolve; })).mockResolvedValueOnce({ trades: [trade('UK.L', 'GBp')] });
        const view = render(<PaperTradingView locale="en" />);
        mocks.params = new URLSearchParams('tab=paper&ticker=UK.L');
        view.rerender(<PaperTradingView locale="en" />);
        expect(await screen.findByRole('article')).toHaveTextContent('27 GBp');
        await act(async () => finish({ trades: [trade('FOO.MC', 'EUR')] }));
        expect(screen.queryByText(/FOO.MC|GBP/)).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Back to UK.L' })).toHaveAttribute('href', '/research/UK.L?view=fuentes#paper-trading');
    });

    it.each(['ticker=', 'ticker=../foo', 'ticker=FOO&ticker=BAR'])('una referencia ambigua no cae en resultados globales: %s', (query) => {
        mocks.params = new URLSearchParams('tab=paper&' + query);
        render(<PaperTradingView />);
        expect(screen.getByRole('alert')).toHaveTextContent('No se reconoce el ticker');
        expect(mocks.book).not.toHaveBeenCalled();
        expect(mocks.company).not.toHaveBeenCalled();
    });
});
