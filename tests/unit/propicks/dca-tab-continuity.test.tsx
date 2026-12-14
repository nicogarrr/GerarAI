import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import type { ProPick } from '@/lib/actions/proPicks.actions';

const { runWalkForwardBacktest, generateProPicksForStrategy, generateEnhancedProPicksWithRun } = vi.hoisted(() => ({
    runWalkForwardBacktest: vi.fn(),
    generateProPicksForStrategy: vi.fn(),
    generateEnhancedProPicksWithRun: vi.fn(),
}));
vi.mock('@/lib/actions/propicks-backtest.actions', () => ({ runWalkForwardBacktest }));
vi.mock('@/lib/actions/proPicks.actions', () => ({ generateProPicksForStrategy, generateEnhancedProPicksWithRun, getAvailableStrategies: async () => [] }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: async () => ({ items: [] }) }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));

// Hijos pesados (cada uno con su propio test o sus propias server actions):
// aquí solo se comprueba lo que ProPicksTabs les pasa y cuándo los monta.
vi.mock('@/components/proPicks/EnhancedProPicksContent', () => ({
    default: (props: { initialPicks: ProPick[]; generatedAt?: string; initialPassedCount: number | null; onRunUpdated: (a: string | null) => void }) => (
        <div data-testid="picks">
            picks:{props.initialPicks.length} run:{props.generatedAt ?? 'none'} passed:{String(props.initialPassedCount)}
            <button onClick={() => props.onRunUpdated('2026-11-01')}>nuevo-run</button>
        </div>
    ),
}));
vi.mock('@/components/proPicks/RadarDcaView', () => ({ default: () => <div>vista-oportunidades-DCA</div> }));
vi.mock('@/components/proPicks/GemsView', () => ({ default: () => <div>vista-joyas</div> }));
vi.mock('@/components/proPicks/PaperTradingView', () => ({ default: () => <div>vista-paper</div> }));
vi.mock('@/components/proPicks/TrackRecordView', () => ({ default: () => <div>vista-track-record</div> }));
const dca = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/dca-signals.actions', () => ({ getDcaBacktest: dca }));
vi.mock('@/components/watchlist/DcaHitRatesCard', () => ({ default: () => null }));
vi.mock('@/components/proPicks/WalkForwardResults', () => ({
    default: ({ result }: { result: { months: number } }) => <div>walk-forward:{result.months}</div>,
}));
vi.mock('@/components/proPicks/StrategySelector', () => ({
    default: (props: { currentStrategy: string; onStrategyChange: (id: string) => void }) => (
        <div>
            selector:{props.currentStrategy}
            <button onClick={() => props.onStrategyChange('value')}>elegir-value</button>
            <button onClick={() => props.onStrategyChange('momentum')}>elegir-momentum</button>
        </div>
    ),
}));
vi.mock('@/components/proPicks/StrategyFactsheet', () => ({
    default: (props: { strategyId: string; name: string; available: boolean }) => (
        <div>
            ficha:{props.strategyId}:{props.name}:{props.available ? 'disponible' : 'sin-datos'}
        </div>
    ),
}));
vi.mock('@/components/proPicks/MonthlyRebalanceView', () => ({
    default: (props: { currentPicks: ProPick[]; picksStatus: string; picksError: string | null; strategyId: string; strategyName?: string }) => (
        <div>
            rebalanceo:{props.strategyId}:{props.strategyName}:{props.picksStatus}:{props.currentPicks.map((p) => p.symbol).join(',')}:{props.picksError ?? ''}
        </div>
    ),
}));

import ProPicksTabs from '@/components/proPicks/ProPicksTabs';

const strategies = [
    { id: 'adaptive', name: 'Adaptativa', description: 'd' },
    { id: 'value', name: 'Value', description: 'd' },
];


beforeEach(() => {
    dca.mockReset();
    runWalkForwardBacktest.mockReset().mockResolvedValue({ error: 'walk-forward fixture' });
});

it('no monta el formulario DCA antes de abrir Backtest', () => {
    render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
    expect(screen.queryByTestId('dca-backtest')).not.toBeInTheDocument();
    expect(dca).not.toHaveBeenCalled();
});

it.each(['success', 'error'] as const)('conserva ASTS y su respuesta al volver (%s)', async (outcome) => {
    let resolve!: (value: unknown) => void;
    dca.mockReturnValue(new Promise(r => { resolve = r; }));
    render(<ProPicksTabs initialTab="backtest" strategies={strategies} initialPicks={[]} />);
    const ticker = await screen.findByLabelText('Ticker');
    fireEvent.change(ticker, { target: { value: 'ASTS' } });
    fireEvent.submit(ticker.closest('form')!);
    expect(dca).toHaveBeenCalledWith(expect.objectContaining({ symbol: 'ASTS' }));
    fireEvent.click(screen.getByRole('button', { name: 'Resultados simulados de la IA' }));
    expect(ticker).not.toBeVisible();
    await act(async () => resolve(outcome === 'success'
        ? { data: { available: true, symbol: 'ASTS', months: 7, plans: [], levels: [], params_version: 'fixture-test' }, error: null }
        : { data: null, error: 'RESPUESTA DE ASTS' }));
    fireEvent.click(screen.getByRole('button', { name: /^Backtest$/ }));
    expect(screen.getByLabelText('Ticker')).toBe(ticker);
    expect(ticker).toHaveValue('ASTS');
    expect(ticker).toBeEnabled();
    if (outcome === 'success') expect(screen.getByText(/fixture-test/)).toBeVisible();
    else expect(within(screen.getByTestId('dca-backtest')).getByRole('alert')).toHaveTextContent('RESPUESTA DE ASTS');
    expect(dca).toHaveBeenCalledOnce();
});

it('conserva el timeout y el enlace de recuperación al volver desde otra pestaña principal', async () => {
    dca.mockReturnValue(new Promise(() => {}));
    render(<ProPicksTabs initialTab="backtest" strategies={strategies} initialPicks={[]} />);
    const ticker = await screen.findByLabelText('Ticker');
    vi.useFakeTimers();
    try {
        fireEvent.change(ticker, { target: { value: 'ASTS' } });
        fireEvent.submit(ticker.closest('form')!);
        fireEvent.mouseDown(screen.getByRole('tab', { name: 'Selección IA' }));
        expect(ticker).not.toBeVisible();
        await act(() => vi.advanceTimersByTimeAsync(45_000));
        fireEvent.mouseDown(screen.getByRole('tab', { name: /^Backtest$/ }));
        expect(ticker).toBeVisible();
        expect(ticker).toHaveValue('ASTS');
        expect(within(screen.getByTestId('dca-backtest')).getByRole('link', { name: 'Recargar la página' }))
            .toHaveAttribute('href', '/propicks?tab=backtest');
        expect(dca).toHaveBeenCalledOnce();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    } finally {
        vi.useRealTimers();
    }
});
