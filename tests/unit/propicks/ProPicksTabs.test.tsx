import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProPick } from '@/lib/actions/proPicks.actions';

const { runWalkForwardBacktest, generateProPicksForStrategy, generateEnhancedProPicksWithRun } = vi.hoisted(() => ({
    runWalkForwardBacktest: vi.fn(),
    generateProPicksForStrategy: vi.fn(),
    generateEnhancedProPicksWithRun: vi.fn(),
}));
vi.mock('@/lib/actions/propicks-backtest.actions', () => ({ runWalkForwardBacktest }));
vi.mock('@/lib/actions/proPicks.actions', () => ({ generateProPicksForStrategy, generateEnhancedProPicksWithRun, getAvailableStrategies: async () => strategies }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: async () => ({ items: [] }) }));
const navigate = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: navigate }) }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));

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
vi.mock('@/components/proPicks/DcaBacktestPanel', () => ({
    default: ({ requestState, onRequestState, unavailable, unavailableNote }: { requestState: string; onRequestState: (state: string) => void; unavailable: boolean; unavailableNote?: string }) => (
        <div>panel-dca <button disabled={unavailable} onClick={() => onRequestState('reload')}>dca:{requestState}</button>{unavailableNote && <p role="note">{unavailableNote}</p>}</div>
    ),
}));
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
    default: (props: { strategyId: string; name: string; available: boolean; backtest?: { months?: number } | null; loading?: boolean; error?: string | null }) => (
        <div>
            <span>ficha:{props.strategyId}:{props.name}:{props.available ? 'disponible' : 'sin-datos'}</span>
            <span>bt:{props.backtest ? `run:${props.backtest.months}` : props.loading ? 'calculando' : props.error ? 'error' : 'sin-run'}</span>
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

import ProPicksPage from '@/app/(root)/propicks/page';
import ProPicksTabs from '@/components/proPicks/ProPicksTabs';
import { LocaleProvider } from '@/lib/i18n/client';

const pick = (symbol: string, asOf = '2026-10-27'): ProPick =>
    ({ symbol, company: symbol, score: 80, grade: 'A', asOf, categoryScores: {}, reasons: [], confidenceReasons: [], confidence: 80, confidenceLevel: 'Alta', facts: {} }) as unknown as ProPick;

const strategies = [
    { id: 'adaptive', name: 'Adaptativa', description: 'd' },
    { id: 'value', name: 'Value', description: 'd' },
];

function openTab(name: string) {
    const tab = screen.queryByRole('tab', { name });
    if (tab) {
        fireEvent.mouseDown(tab, { button: 0 });
        return;
    }
    let button = screen.queryByRole('button', { name });
    if (!button) {
        const group = name === 'Resultados simulados de la IA' ? /Backtest/ : /Selección IA/;
        fireEvent.mouseDown(screen.getByRole('tab', { name: group }), { button: 0 });
        button = screen.getByRole('button', { name });
    }
    fireEvent.click(button);
}

beforeEach(() => {
    vi.clearAllMocks();
    runWalkForwardBacktest.mockResolvedValue({ months: 12 });
    generateProPicksForStrategy.mockResolvedValue([pick('AAPL')]);
});

describe('ProPicksTabs', () => {
    it('el deep link DCA no espera la selección IA y abre otras vistas bajo demanda', async () => {
        generateEnhancedProPicksWithRun.mockRejectedValueOnce(new Error('la lectura de picks no debe iniciarse'));
        try {
            render(await ProPicksPage({ searchParams: Promise.resolve({ tab: 'oportunidades' }) }));
            expect(screen.getByRole('button', { name: 'Oportunidades DCA', pressed: true })).toBeVisible();
            expect(await screen.findByText('vista-oportunidades-DCA')).toBeVisible();
            expect(screen.queryByTestId('picks')).toBeNull();
            expect(generateEnhancedProPicksWithRun).not.toHaveBeenCalled();
            fireEvent.mouseDown(screen.getByRole('tab', { name: /Estrategia/ }), { button: 0 });
            expect(navigate).toHaveBeenCalledWith('/?tab=estrategia', { scroll: false });
            expect(generateProPicksForStrategy).not.toHaveBeenCalled();
        } finally {
            generateEnhancedProPicksWithRun.mockReset();
        }
    });

    it.each([
        { locale: 'es', label: 'Estrategia y rebalanceo', tab: undefined },
        { locale: 'en', label: 'Strategy & rebalancing', tab: 'estrategia' },
    ] as const)('restaura la estrategia del enlace en selector, ficha y rebalanceo ($locale)', async ({ locale, label, tab }) => {
        generateEnhancedProPicksWithRun.mockResolvedValueOnce({ picks: [pick('GLOBAL')], runAsOf: '2026-10-27' });
        generateProPicksForStrategy.mockResolvedValueOnce([pick('VAL')]);
        const page = await ProPicksPage({ searchParams: Promise.resolve({ tab, strategy: 'value' }) });
        render(<LocaleProvider locale={locale}>{page}</LocaleProvider>);
        expect(screen.getByRole('tab', { name: label })).toHaveAttribute('aria-selected', 'true');
        expect(await screen.findByText('selector:value')).toBeVisible();
        expect(await screen.findByText(/ficha:value:.*:disponible/)).toBeVisible();
        expect(await screen.findByText(/rebalanceo:value:.*:ready:VAL/)).toBeVisible();
        expect(generateProPicksForStrategy).toHaveBeenCalledExactlyOnceWith('value');
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it.each([
        { strategy: 'no-existe' },
        { strategy: ['value', 'adaptive'] },
        { strategy: 'value', tab: 'picks' },
        { strategy: 'value', tab: ['estrategia', 'backtest'] },
    ])('una estrategia ambigua o ajena a la vista no inicia cálculos: %j', async params => {
        generateEnhancedProPicksWithRun.mockResolvedValueOnce({ picks: [], runAsOf: '2026-10-27' });
        render(await ProPicksPage({ searchParams: Promise.resolve(params) }));
        expect(screen.getByRole('tab', { name: 'Selección IA' })).toHaveAttribute('aria-selected', 'true');
        expect(generateProPicksForStrategy).not.toHaveBeenCalled();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('seleccionar, cambiar de pestaña y volver conserva la estrategia sin perder el contexto de la URL', async () => {
        const previous = window.location.href;
        try {
            window.history.replaceState(null, '', '/propicks?origen=explorar#detalle');
            render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" />);
            openTab('Estrategia y rebalanceo');
            fireEvent.click(await screen.findByText('elegir-value'));
            await screen.findByText(/rebalanceo:value:.*:ready/);
            const share = new URL(window.location.href);
            expect(Object.fromEntries(share.searchParams)).toEqual({ origen: 'explorar', tab: 'estrategia', strategy: 'value' });
            expect(share.hash).toBe('#detalle');
            openTab('Selección IA');
            expect(window.location.search).toBe('?origen=explorar');
            openTab('Estrategia y rebalanceo');
            expect(window.location.href).toBe(share.href);
            expect(await screen.findByText('selector:value')).toBeVisible();
            expect(generateProPicksForStrategy.mock.calls.filter(([id]) => id === 'value')).toHaveLength(1);
            expect(runWalkForwardBacktest).not.toHaveBeenCalled();
        } finally {
            window.history.replaceState(null, '', previous);
        }
    });

    it('muestra las 8 pestañas y arranca en Selección IA con los datos del servidor', () => {
        render(<ProPicksTabs strategies={strategies} initialPicks={[pick('A'), pick('B')]} generatedAt="2026-10-27" passedCount={7} />);
        expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
            'Selección IA',
            'Estrategia y rebalanceo',
            'Backtest',
        ]);
        expect(screen.getByRole('tab', { name: 'Selección IA' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByTestId('picks')).toHaveTextContent('picks:2 run:2026-10-27 passed:7');
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
        expect(generateProPicksForStrategy).not.toHaveBeenCalled();
    });

    it('Joyas solo monta GemsView al abrirla, y la selección sigue montada pero oculta', async () => {
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        expect(screen.queryByText('vista-joyas')).not.toBeInTheDocument();
        openTab('Joyas');
        expect(await screen.findByText('vista-joyas')).toBeInTheDocument();
        const picksPanel = screen.getByTestId('picks').parentElement as HTMLElement;
        expect(picksPanel).toBeInTheDocument();
        expect(picksPanel).toHaveAttribute('hidden');
    });

    it('Paper trading muestra su vista', async () => {
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Resultados simulados de la IA');
        expect(await screen.findByText('vista-paper')).toBeInTheDocument();
    });

    it('La pestaña Backtest lanza el walk-forward una sola vez al abrirse y enseña el resultado', async () => {
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        expect(await screen.findByText('walk-forward:12')).toBeInTheDocument();
        expect(runWalkForwardBacktest).toHaveBeenCalledTimes(1);
        expect(await screen.findByText('vista-track-record')).toBeInTheDocument();
        expect(await screen.findByText('panel-dca')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Ejecutar backtest' })).toBeEnabled();
        // Cambiar de pestaña y volver no relanza la corrida.
        openTab('Joyas');
        openTab('Backtest');
        await screen.findByText('walk-forward:12');
        expect(runWalkForwardBacktest).toHaveBeenCalledTimes(1);
    });

    it('RM-18: la ficha de estrategia recibe el backtest global de la pestaña', async () => {
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Estrategia y rebalanceo');
        // Sin visitar Backtesting la ficha declara que no hay run.
        expect(await screen.findByText(/ficha:adaptive/)).toBeInTheDocument();
        expect(screen.getByText(/bt:sin-run/)).toBeInTheDocument();
        runWalkForwardBacktest.mockResolvedValueOnce({ months: 12, retornoNeto: 8 });
        openTab('Backtest');
        await screen.findByText('walk-forward:12');
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/bt:run:12/)).toBeInTheDocument();
        expect(runWalkForwardBacktest).toHaveBeenCalledTimes(1);
    });

    it('mientras calcula deshabilita el botón y avisa; «Ejecutar backtest» repite la corrida', async () => {
        let resolve!: (v: unknown) => void;
        runWalkForwardBacktest.mockReturnValueOnce(new Promise((r) => (resolve = r)));
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        const busy = await screen.findByRole('button', { name: 'Calculando...' });
        expect(busy).toBeDisabled();
        expect(screen.getByText(/Calculando backtest walk-forward/)).toBeInTheDocument();
        expect(await screen.findByText(/walk-forward está en curso/)).toBeInTheDocument();
        await act(async () => resolve({ months: 6 }));
        expect(await screen.findByText('walk-forward:6')).toBeInTheDocument();
        runWalkForwardBacktest.mockResolvedValueOnce({ months: 24 });
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect(await screen.findByText('walk-forward:24')).toBeInTheDocument();
        expect(runWalkForwardBacktest).toHaveBeenCalledTimes(2);
    });

    it('si el servidor devuelve un valor inesperado (null) se muestra el error en vez de romper', async () => {
        runWalkForwardBacktest.mockResolvedValue(null as never);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        expect(await screen.findByText(/No se pudo completar el backtest/)).toBeInTheDocument();
    });

    it('un error devuelto por el servidor se muestra y Reintentar vuelve a llamar', async () => {
        runWalkForwardBacktest.mockResolvedValueOnce({ error: 'Sin datos de precios' });
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        expect(await screen.findByText('Sin datos de precios')).toBeInTheDocument();
        expect(screen.queryByText(/walk-forward:/)).not.toBeInTheDocument();
        runWalkForwardBacktest.mockResolvedValueOnce({ months: 9 });
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText('walk-forward:9')).toBeInTheDocument();
        expect(screen.queryByText('Sin datos de precios')).not.toBeInTheDocument();
    });

    it('una excepción (Error o valor suelto) también se muestra como error', async () => {
        runWalkForwardBacktest.mockRejectedValueOnce(new Error('Red caída'));
        const { unmount } = render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo completar el backtest.');
        expect(screen.queryByText('Red caída')).not.toBeInTheDocument();
        unmount();
        runWalkForwardBacktest.mockRejectedValueOnce('texto suelto');
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Backtest');
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo completar el backtest.');
        expect(screen.queryByText('texto suelto')).not.toBeInTheDocument();
    });

    it.each([
        ['es', 'Backtest', 'Calculando...', 'Ejecutar backtest', 'Recargar la página', 'Reintentar'],
        ['en', 'Backtest', 'Calculating...', 'Run backtest', 'Reload the page', 'Retry'],
    ] as const)('limita a 60 s sin encolar otra action en el mismo documento (%s)', async (locale, tab, calculating, run, reload, retry) => {
        vi.useFakeTimers();
        try {
            let complete!: (value: { months: number }) => void;
            runWalkForwardBacktest.mockReturnValueOnce(new Promise((resolve) => { complete = resolve; }));
            const { unmount } = render(<LocaleProvider locale={locale}><ProPicksTabs strategies={strategies} initialPicks={[]} /></LocaleProvider>);
            openTab(tab);
            await act(() => vi.advanceTimersByTimeAsync(59_999));
            expect(screen.getByRole('button', { name: calculating })).toBeDisabled();
            await act(() => vi.advanceTimersByTimeAsync(1));
            expect(screen.getByRole('alert')).toHaveTextContent(/60/);
            expect(screen.getByRole('note', { name: '' })).toHaveTextContent(locale === 'es' ? /recargar la página/ : /reload the page/);
            expect(screen.getByRole('link', { name: reload })).toHaveAttribute('href', '/propicks?tab=backtest');
            expect(screen.getByRole('button', { name: run })).toBeDisabled();
            expect(screen.queryByRole('button', { name: retry })).not.toBeInTheDocument();
            await act(async () => complete({ months: 99 }));
            expect(screen.queryByText('walk-forward:99')).not.toBeInTheDocument();
            expect(runWalkForwardBacktest).toHaveBeenCalledTimes(1);
            unmount();
            render(<LocaleProvider locale={locale}><ProPicksTabs initialTab="backtest" strategies={strategies} initialPicks={[]} /></LocaleProvider>);
            expect(screen.getByRole('button', { name: run })).toBeEnabled();
            expect(runWalkForwardBacktest).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it.each([
        ['es', 'No se terminaron de cargar los precios históricos en 45 segundos.', 'Reintentar'],
        ['en', 'Historical prices did not finish loading within 45 seconds.', 'Retry'],
    ] as const)('el plazo de precios tiene copy propio y permite reintentar (%s)', async (locale, copy, retry) => {
        runWalkForwardBacktest.mockResolvedValueOnce({ timeout: 'price_prefetch' });
        render(<LocaleProvider locale={locale}><ProPicksTabs strategies={strategies} initialPicks={[]} /></LocaleProvider>);
        openTab('Backtest');
        expect(await screen.findByRole('alert')).toHaveTextContent(copy);
        runWalkForwardBacktest.mockResolvedValueOnce({ months: 7 });
        fireEvent.click(screen.getByRole('button', { name: retry }));
        expect(await screen.findByText('walk-forward:7')).toBeVisible();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('un DCA sin respuesta bloquea acciones de backtest nuevas y conserva su estado al cambiar de pestaña', async () => {
        render(<ProPicksTabs initialTab="backtest" strategies={strategies} initialPicks={[]} />);
        fireEvent.click(await screen.findByRole('button', { name: 'dca:idle' }));
        expect(screen.getByRole('button', { name: 'Ejecutar backtest' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Resultados simulados de la IA' }));
        fireEvent.click(screen.getByRole('button', { name: 'Backtest' }));
        expect(await screen.findByRole('button', { name: 'dca:reload' })).toBeVisible();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('Estrategia: carga los picks de la estrategia activa (no los iniciales) y los pasa al rebalanceo', async () => {
        let resolve!: (v: ProPick[]) => void;
        generateProPicksForStrategy.mockReturnValueOnce(new Promise((r) => (resolve = r)));
        render(<ProPicksTabs strategies={strategies} initialPicks={[pick('INICIAL')]} generatedAt="2026-10-27" />);
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText('selector:adaptive')).toBeInTheDocument();
        expect(await screen.findByText('ficha:adaptive:Adaptativa:disponible')).toBeInTheDocument();
        expect(await screen.findByText(/^rebalanceo:adaptive:Adaptativa:loading::/)).toBeInTheDocument();
        expect(generateProPicksForStrategy).toHaveBeenCalledWith('adaptive');
        await act(async () => resolve([pick('AAPL'), pick('MSFT')]));
        expect(await screen.findByText(/rebalanceo:adaptive:Adaptativa:ready:AAPL,MSFT:/)).toBeInTheDocument();
        expect(screen.queryByText(/INICIAL/)).not.toBeInTheDocument();
    });

    it('cambiar de estrategia carga la nueva; volver a una ya cargada no pide de nuevo', async () => {
        generateProPicksForStrategy.mockImplementation(async (id: string) => [pick(id === 'value' ? 'VAL' : 'ADA')]);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" />);
        openTab('Estrategia y rebalanceo');
        await screen.findByText(/ready:ADA/);
        fireEvent.click(await screen.findByText('elegir-value'));
        await screen.findByText(/rebalanceo:value:Value:ready:VAL/);
        expect(generateProPicksForStrategy).toHaveBeenLastCalledWith('value');
        const calls = generateProPicksForStrategy.mock.calls.length;
        fireEvent.click(screen.getByText('elegir-momentum'));
        // Momentum no la provee el servidor: ficha «sin datos» con el nombre del catálogo.
        expect(await screen.findByText(/ficha:momentum:Momentum:sin-datos/)).toBeInTheDocument();
        await waitFor(() => expect(generateProPicksForStrategy.mock.calls.length).toBe(calls + 1));
        expect(generateProPicksForStrategy).toHaveBeenLastCalledWith('momentum');
    });

    it('si la carga de picks falla muestra el error y cambiar de estrategia lo limpia', async () => {
        generateProPicksForStrategy.mockRejectedValueOnce(new Error('boom'));
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} />);
        openTab('Estrategia y rebalanceo');
        expect(
            await screen.findByText(/rebalanceo:adaptive:Adaptativa:error::?.*No se pudieron cargar los picks de esta estrategia\./),
        ).toBeInTheDocument();
        generateProPicksForStrategy.mockResolvedValueOnce([pick('VAL')]);
        fireEvent.click(await screen.findByText('elegir-value'));
        expect(await screen.findByText(/rebalanceo:value:Value:ready:VAL:$/)).toBeInTheDocument();
    });

    it.each([
        { locale: 'es', changed: '2026-11-01', warning: 'fechas distintas' },
        { locale: 'en', changed: '2026-10-25', warning: 'different dates' },
    ] as const)('no reintenta ni entrega al rebalanceo una estrategia de otro corte ($locale)', async ({ locale, changed, warning }) => {
        // El límite del doble permite detectar una regresión sin dejar un
        // ciclo infinito de promesas resueltas dentro de la propia prueba.
        generateProPicksForStrategy.mockImplementation(async () => {
            if (generateProPicksForStrategy.mock.calls.length > 3) throw new Error('test: retry loop');
            return [pick('OTRO', changed)];
        });
        render(
            <LocaleProvider locale={locale}>
                <ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" initialTab="estrategia" />
            </LocaleProvider>,
        );
        await screen.findByText(/rebalanceo:.*:(?:error|ready):/);
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(1);
        expect(screen.getByText(/rebalanceo:.*:error:/)).toHaveTextContent(warning);
        expect(screen.queryByText(/OTRO/)).toBeNull();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('sin corte inicial adopta el primero coherente una sola vez y reutiliza su caché', async () => {
        generateProPicksForStrategy.mockImplementation(async () => {
            if (generateProPicksForStrategy.mock.calls.length > 3) throw new Error('test: retry loop');
            return [pick('PRIMERO')];
        });
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} initialTab="estrategia" />);
        await screen.findByText(/ready:PRIMERO/);
        openTab('Selección IA');
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/ready:PRIMERO/)).toBeInTheDocument();
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(1);
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('rechaza una mezcla de cortes y permite recuperar mediante un run explícito', async () => {
        generateProPicksForStrategy.mockResolvedValueOnce([pick('UNO'), pick('DOS', '2026-11-01')]);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" initialTab="estrategia" />);
        expect(await screen.findByText(/rebalanceo:.*:(?:error|ready):/)).toHaveTextContent(/:error:.*fechas distintas/);
        expect(screen.queryByText(/ready:UNO/)).toBeNull();
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(1);
        openTab('Selección IA');
        fireEvent.click(screen.getByText('nuevo-run'));
        generateProPicksForStrategy.mockResolvedValueOnce([pick('NUEVO', '2026-11-01')]);
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/ready:NUEVO:$/)).toBeInTheDocument();
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(2);
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('un fallo en otra estrategia no borra el dato coherente ni genera una selección nueva', async () => {
        generateProPicksForStrategy
            .mockResolvedValueOnce([pick('ADA')])
            .mockResolvedValueOnce([pick('VAL')])
            .mockResolvedValueOnce([pick('OTRO', '2026-11-01')]);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" initialTab="estrategia" />);
        await screen.findByText(/ready:ADA/);
        fireEvent.click(screen.getByText('elegir-value'));
        await screen.findByText(/ready:VAL/);
        fireEvent.click(screen.getByText('elegir-momentum'));
        await screen.findByText(/:error:.*fechas distintas/);
        fireEvent.click(screen.getByText('elegir-value'));
        expect(await screen.findByText(/ready:VAL:$/)).toBeInTheDocument();
        expect(generateProPicksForStrategy.mock.calls).toEqual([['adaptive'], ['value'], ['momentum']]);
        expect(generateEnhancedProPicksWithRun).not.toHaveBeenCalled();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('un reintento explícito tras una respuesta de otra fecha recupera el mismo corte', async () => {
        generateProPicksForStrategy
            .mockResolvedValueOnce([pick('OTRO', '2026-10-25')])
            .mockResolvedValueOnce([pick('BIEN')]);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" initialTab="estrategia" />);
        await screen.findByText(/:error:.*fechas distintas/);
        openTab('Selección IA');
        expect(screen.getByTestId('picks')).toHaveTextContent('run:2026-10-27');
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/ready:BIEN:$/)).toBeInTheDocument();
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(2);
        expect(generateEnhancedProPicksWithRun).not.toHaveBeenCalled();
        expect(runWalkForwardBacktest).not.toHaveBeenCalled();
    });

    it('un run nuevo desde Selección IA invalida los picks cacheados y se recargan al volver a Estrategia', async () => {
        generateProPicksForStrategy.mockResolvedValueOnce([pick('VIEJO', '2026-10-27')]);
        render(<ProPicksTabs strategies={strategies} initialPicks={[]} generatedAt="2026-10-27" />);
        openTab('Estrategia y rebalanceo');
        await screen.findByText(/ready:VIEJO/);
        openTab('Selección IA');
        fireEvent.click(screen.getByText('nuevo-run'));
        generateProPicksForStrategy.mockResolvedValueOnce([pick('NUEVO', '2026-11-01')]);
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/ready:NUEVO/)).toBeInTheDocument();
        expect(screen.queryByText(/VIEJO/)).not.toBeInTheDocument();
        expect(generateProPicksForStrategy).toHaveBeenCalledTimes(2);
    });

    it('sin estrategias del servidor la ficha de la estrategia inicial queda sin datos', async () => {
        render(<ProPicksTabs strategies={[]} initialPicks={[]} />);
        openTab('Estrategia y rebalanceo');
        expect(await screen.findByText(/ficha:adaptive:.*:sin-datos/)).toBeInTheDocument();
    });
});


it('el enlace desde la cuenta demo abre directamente los resultados de IA', async () => {
    render(<ProPicksTabs strategies={strategies} initialPicks={[]} initialTab="paper" />);
    expect(screen.getByRole('button', { name: 'Resultados simulados de la IA' })).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByText('vista-paper')).toBeInTheDocument();
});
