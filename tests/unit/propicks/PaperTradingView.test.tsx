import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PaperState, PaperScore, PaperTradeView } from '@/lib/actions/paper-trading.actions';
const mocks = vi.hoisted(() => ({ load: vi.fn(), feed: vi.fn(), close: vi.fn() }));
vi.mock('@/lib/actions/paper-trading.actions', () => ({ getPaperTrading: mocks.load, feedPaperProposalsNow: mocks.feed, closePaperProposal: mocks.close }));
import PaperTradingView, { PaperTradingContent } from '@/components/proPicks/PaperTradingView';
const empty = (): PaperState => ({ trades: [], score: { groups: [] } });
const group = (over: Partial<PaperScore['groups'][number]> = {}): PaperScore['groups'][number] => ({
    horizon: 'five_years', currency: 'EUR', proposals: 10, closed: 4, open: 6, wins: 3, losses: 1,
    flat: 0, hit_rate: 0.75, realized_pnl: '12.5', unrealized_pnl: null, missing_marks: 2, ...over,
});
beforeEach(() => vi.clearAllMocks());

describe('Paper trading read-only loading and local mocked feed', () => {
    it('loads once and separates simulated model results from the manual demo account', async () => {
        let finish!: (data: PaperState) => void;
        mocks.load.mockReturnValue(new Promise(resolve => { finish = resolve; }));
        render(<PaperTradingView />);
        expect(screen.getByRole('status')).toHaveTextContent('Cargando cartera simulada');
        await act(async () => finish(empty()));
        expect(screen.getByRole('heading', { name: 'Resultados simulados de la IA' })).toBeVisible();
        const demo = screen.getByRole('link', { name: 'Ir a mi cuenta demo' });
        expect(demo).toBeVisible();
        expect(demo).toHaveAttribute('href', '/paper-trading');
        const intro = 'Seguimiento de propuestas simuladas del modelo, no de tus operaciones manuales.';
        expect(screen.queryByText(intro)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Resultados simulados de la IA' }));
        expect(screen.getByText(intro)).toBeVisible();
        expect(screen.getByRole('link', { name: 'Ir a mi cuenta demo' })).toBe(demo);
        expect(mocks.close).not.toHaveBeenCalled();
        expect(mocks.load).toHaveBeenCalledOnce();
        expect(mocks.feed).not.toHaveBeenCalled();
    });
    it('reports rejected loading without showing empty data or allowing generation', async () => {
        mocks.load.mockRejectedValue(new Error('offline'));
        render(<PaperTradingView />);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar la cartera simulada.');
        expect(screen.queryByText(/Sin propuestas del modelo/)).not.toBeInTheDocument();
        // Reintentar sí (nueva petición, A11); generar propuestas, no.
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeEnabled();
        expect(screen.queryByRole('button', { name: 'Generar propuestas simuladas' })).not.toBeInTheDocument();
    });
    it('retries a timed-out read without exposing generation, then ignores its late result', async () => {
        let finish!: (data: PaperState) => void;
        mocks.load.mockReset()
            .mockReturnValueOnce(new Promise<PaperState>((resolve) => { finish = resolve; }))
            .mockResolvedValueOnce(empty());
        vi.useFakeTimers();
        try {
            render(<PaperTradingView />);
            await act(async () => { await vi.advanceTimersByTimeAsync(34_999); });
            expect(screen.getByRole('status')).toHaveTextContent(/Cargando cartera simulada/);
            await act(async () => { await vi.advanceTimersByTimeAsync(1); });
            expect(screen.getByRole('alert')).toHaveTextContent(/no respondió en 35 segundos/);
            expect(screen.queryByRole('button', { name: 'Generar propuestas simuladas' })).not.toBeInTheDocument();
            fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
            await act(async () => {});
            expect(screen.getByRole('heading', { name: 'Resultados simulados de la IA' })).toBeInTheDocument();
            await act(async () => finish({ ...empty(), error: 'late' }));
            expect(screen.queryByRole('alert')).not.toBeInTheDocument();
            expect(mocks.load).toHaveBeenCalledTimes(2);
            expect(mocks.feed).not.toHaveBeenCalled();
        } finally { vi.useRealTimers(); }
    });

    it('respects an explicit action error and does not interpret it as an empty portfolio', async () => {
        mocks.load.mockResolvedValue({ ...empty(), error: 'No se pudo cargar la cartera simulada.' });
        render(<PaperTradingView />);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar la cartera simulada.');
        expect(screen.queryByText(/Sin propuestas del modelo/)).not.toBeInTheDocument();
    });
    it.each([false, true])('ignores late response after unmount, rejected=%s', async rejected => {
        let finish!: (data: PaperState) => void;
        let fail!: (reason: Error) => void;
        mocks.load.mockReturnValue(new Promise((resolve, reject) => { finish = resolve; fail = reject; }));
        const view = render(<PaperTradingView />);
        view.unmount();
        await act(async () => { if (rejected) fail(new Error('late')); else finish(empty()); });
        expect(view.container).toBeEmptyDOMElement();
    });
    it('blocks duplicate generation while pending and after successful queueing', async () => {
        let finish!: (value: { success: true }) => void;
        mocks.feed.mockReturnValue(new Promise(resolve => { finish = resolve; }));
        render(<PaperTradingContent data={empty()} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar propuestas simuladas' }));
        const pending = screen.getByRole('button', { name: 'Encolando generación...' });
        expect(pending).toBeDisabled(); expect(pending).toHaveAttribute('aria-busy', 'true');
        fireEvent.click(pending); expect(mocks.feed).toHaveBeenCalledOnce();
        await act(async () => finish({ success: true }));
        expect(screen.getByText(/Generación en curso/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Generar propuestas simuladas' })).toBeDisabled();
        expect(screen.getByRole('button', { name: 'Generar propuestas simuladas' })).toHaveAttribute('aria-busy', 'false');
    });
    it.each(['rejected', 'unsuccessful'])('recovers from %s feed and permits a successful retry', async mode => {
        if (mode === 'rejected') mocks.feed.mockRejectedValueOnce(new Error('offline'));
        else mocks.feed.mockResolvedValueOnce({ success: false, message: 'quota' });
        mocks.feed.mockResolvedValueOnce({ success: true });
        render(<PaperTradingContent data={empty()} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar propuestas simuladas' }));
        expect(await screen.findByText(/No se pudo encolar/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Generar propuestas simuladas' })).toBeEnabled();
        fireEvent.click(screen.getByRole('button', { name: 'Generar propuestas simuladas' }));
        expect(await screen.findByText(/Generación en curso/)).toBeVisible();
        expect(screen.queryByText(/No se pudo encolar/)).not.toBeInTheDocument();
        expect(mocks.feed).toHaveBeenCalledTimes(2);
    });
    it('keeps currency groups separate, formats ratios and distinguishes missing net data from zero', () => {
        render(<PaperTradingContent data={{ trades: [], score: { groups: [
            group(), group({ horizon: 'short', currency: 'sin_datos', hit_rate: null, realized_pnl_net: null }),
            group({ currency: 'USD', realized_pnl_net: '0', closed_net: 2, closed_distorted: 1 }),
        ] } }} />);
        const eur = screen.getByRole('heading', { name: 'Tesis 5 años · EUR' }).closest('article')!;
        expect(eur).toHaveTextContent('75 %');
        expect(eur).toHaveTextContent('12,5');
        expect(eur).toHaveTextContent('0 de 4');
        expect(within(eur).getByText('Resultado neto cerrado').nextElementSibling).toHaveTextContent('Sin datos');
        const usd = screen.getByRole('heading', { name: 'Tesis 5 años · USD' }).closest('article')!;
        expect(within(usd).getByText('Resultado neto cerrado').nextElementSibling).toHaveTextContent('0');
        expect(usd).toHaveTextContent('2 de 4');
        expect(screen.getByRole('heading', { name: 'Operación a 30 días · Sin divisa' })).toBeVisible();
        expect(screen.getByText(/Divisas separadas/)).toHaveTextContent('otra divisa nunca convertida');
    });
    it('renders supplied proposal cards and hides the empty-feed control', () => {
        const trade: PaperTradeView = { id: 1, ticker: 'LOCAL', direction: 'long', horizon: 'short', thesis: 'fixture', conviction: '0.5',
            proposed_entry: '100', stop: '90', target: '120', inference_basis: 'local', status: 'pending', currency: 'EUR',
            created_at: '2026-01-01T00:00:00Z', entry_price: null, exit_price: null, mark_price: null, entry_at: null,
            exit_at: null, mark_at: null, realized_pnl: null, unrealized_pnl: null, close_reason: null };
        render(<PaperTradingContent data={{ ...empty(), trades: [trade] }} />);
        expect(screen.getByRole('article', { name: 'Propuesta simulada LOCAL' })).toBeVisible();
        expect(screen.getAllByRole('button')).toEqual([
            screen.getByRole('button', { name: 'Más información: Resultados simulados de la IA' }),
        ]);
        expect(screen.queryByRole('button', { name: 'Generar propuestas simuladas' })).not.toBeInTheDocument();
        expect(screen.queryByText(/Sin propuestas del modelo/)).not.toBeInTheDocument();
    });
});


describe('closing a simulated proposal', () => {
    const trade = (id: number, ticker: string): PaperTradeView => ({ id, ticker, direction: 'long', horizon: 'short', thesis: 'fixture', conviction: '0.5',
        proposed_entry: '100', stop: '90', target: '120', inference_basis: 'local', status: 'open', currency: 'EUR',
        created_at: '2026-01-01T00:00:00Z', entry_price: '100', exit_price: null, mark_price: '105', entry_at: null,
        exit_at: null, mark_at: '2026-01-02T00:00:00Z', realized_pnl: null, unrealized_pnl: '5', close_reason: null });
    const open = () => ({ ...empty(), trades: [{ ...trade(1, 'AAA'), thesis_version_id: 7, thesis_anchor: { id: 7, version: 2, created_at: null, latest_version: 4, superseded: true } }, trade(2, 'BBB')] });

    it('confirms first, prevents another close, and preserves confirmed close if refreshing totals fails', async () => {
        mocks.load.mockResolvedValueOnce(open()).mockResolvedValueOnce({ ...empty(), error: 'offline' });
        let finish!: (value: { success: true; trade: PaperTradeView }) => void;
        mocks.close.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        render(<PaperTradingView />);
        const buttons = await screen.findAllByRole('button', { name: 'Cerrar simulación' });
        fireEvent.click(buttons[0]);
        const dialog = screen.getByRole('dialog', { name: '¿Cerrar la simulación de AAA?' });
        expect(dialog).toHaveTextContent('No se envía una orden real.');
        expect(mocks.close).not.toHaveBeenCalled();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        expect(mocks.close).not.toHaveBeenCalled();
        fireEvent.click(buttons[0]);
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cerrar simulación' }));
        expect(buttons[1]).toBeDisabled();
        fireEvent.click(buttons[1]);
        expect(mocks.close).toHaveBeenCalledExactlyOnceWith(1);
        await act(async () => finish({ success: true, trade: { ...trade(1, 'AAA'), thesis_version_id: 7, status: 'closed', close_reason: 'manual' } }));
        expect(screen.getByText('Motivo de cierre: Cierre anticipado')).toBeVisible();
        expect(screen.getByText(/los totales todavía/)).toBeVisible();
        expect(screen.getByRole('link', { name: 'Ver tesis' })).toHaveAttribute('href', '/research/AAA?view=thesis');
        expect(screen.getByText(/La tesis ha cambiado desde entonces/)).toBeVisible();
        expect(screen.getByRole('button', { name: 'Cerrar simulación' })).toBeEnabled();
    });

    it.each([
        ['price_unavailable', 'There is no recent real price to close the simulation.'],
        ['quote_not_after_entry', 'A quote after entry is missing. The simulation is still open.'],
    ])('localizes known close conflict %s in the EN view', async (reason, text) => {
        mocks.load.mockResolvedValueOnce(open());
        mocks.close.mockResolvedValueOnce({ success: false, reason });
        render(<PaperTradingView locale="en" />);
        fireEvent.click((await screen.findAllByRole('button', { name: 'Close simulation' }))[0]);
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close simulation' }));
        expect(await screen.findByRole('alert')).toHaveTextContent(text);
    });
    it('reports a rejected action in EN and releases the UI lock', async () => {
        mocks.load.mockResolvedValueOnce(open());
        mocks.close.mockRejectedValueOnce(new Error('transport'));
        render(<PaperTradingView locale="en" />);
        fireEvent.click((await screen.findAllByRole('button', { name: 'Close simulation' }))[0]);
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close simulation' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('The simulation close could not be confirmed.');
        expect(screen.getAllByRole('button', { name: 'Close simulation' })[0]).toBeEnabled();
    });
});
