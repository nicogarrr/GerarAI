import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';

const h = vi.hoisted(() => ({
    del: vi.fn(), refreshPrices: vi.fn(), routerRefresh: vi.fn(),
    success: vi.fn(), error: vi.fn(), info: vi.fn(), showError: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: h.routerRefresh }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ deleteHolding: h.del, refreshPortfolioHoldings: h.refreshPrices }));
vi.mock('sonner', () => ({ toast: { success: h.success, error: h.error, info: h.info } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: h.showError }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/common/TrackedAnalysisStatus', () => ({ TrackedAnalysisStatus: () => null }));
vi.mock('@/components/common/ExtendedHoursLine', () => ({ default: () => null }));
vi.mock('@/components/common/AnalystTargetLine', () => ({ default: () => null }));
vi.mock('@/components/portfolio/HoldingSignals', () => {
// Estado estable: las filas memorizan por identidad; un objeto nuevo por
// render repintaría todas las filas en cada render del padre.
const hsState = { signals: null, fairValuesFailed: false, dcaFailed: false };
return {
    DcaLevelChip: () => null, FairValueLine: () => null, useHoldingSignals: () => null, useHoldingSignalsState: () => hsState,
};});
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => <span>import-ibkr</span> }));
vi.mock('@/components/portfolio/ImportImageButton', () => ({ default: () => <span>import-image</span> }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => <span>add-tx</span> }));
import PortfolioHoldings, { holdingGainKnown, sortHoldings } from '@/components/portfolio/PortfolioHoldings';

function holding(over: Record<string, unknown> = {}) {
    return {
        symbol: 'AAPL', quantity: 10, avgPrice: 100, currentPrice: 120, valuationHold: null,
        value: 1200, cost: 1000, gain: 200, gainPercent: 20, nativeCurrency: 'EUR', baseCurrency: 'EUR',
        fxMissing: false, nativeGain: null, nativeCost: null, valueMissing: false,
        firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo', ...over,
    } as any;
}
const desktop = () => within(screen.getByRole('table'));

const order = () => desktop().getAllByRole('row').slice(1).map((row) => row.querySelector('td')?.textContent ?? '');
const rows = [
    holding({ symbol: 'BIG', value: 5000, gainPercent: 5 }),
    holding({ symbol: 'LOSER', value: 800, gainPercent: -30 }),
    holding({ symbol: 'WINNER', value: 1200, gainPercent: 80 }),
    holding({ symbol: 'NOFX', value: 0, gainPercent: 0, fxMissing: true }),
];

describe('Posiciones: ordenar', () => {
    it('por defecto mayor valor; sin valor conocido al final', () => {
        render(<PortfolioHoldings holdings={rows} userId="u" />);
        const symbols = order();
        expect(symbols.findIndex((s) => s.includes('BIG'))).toBeLessThan(symbols.findIndex((s) => s.includes('WINNER')));
        expect(symbols[symbols.length - 1]).toContain('NOFX');
    });

    it('peor rentabilidad primero al elegirlo (móvil y escritorio comparten orden)', () => {
        render(<PortfolioHoldings holdings={rows} userId="u" />);
        fireEvent.change(screen.getByLabelText('Ordenar por'), { target: { value: 'worst' } });
        const symbols = order();
        expect(symbols[0]).toContain('LOSER');
        expect(symbols[symbols.length - 1]).toContain('NOFX');
    });

    it('una G/P desconocida no se cuenta como 0 %', () => {
        expect(sortHoldings(rows, 'best').map((h) => h.symbol)).toEqual(['WINNER', 'BIG', 'LOSER', 'NOFX']);
        expect(sortHoldings(rows, 'symbol').map((h) => h.symbol)).toEqual(['BIG', 'LOSER', 'NOFX', 'WINNER']);
    });

    it('mayor valor: coste en revisión no hunde una posición con valor conocido', () => {
        const rows2 = [
            holding({ symbol: 'SMALL', value: 100 }),
            holding({ symbol: 'BIGREVIEW', value: 9000, fxMissing: true, cost: 0, gainPercent: 0, costReviewMessage: 'en revisión' }),
            holding({ symbol: 'NOVALUE', value: 0, valueMissing: true, fxMissing: true }),
        ];
        expect(sortHoldings(rows2, 'value').map((h) => h.symbol)).toEqual(['BIGREVIEW', 'SMALL', 'NOVALUE']);
    });

    it('con una sola posición no hay selector', () => {
        render(<PortfolioHoldings holdings={[holding()]} userId="u" />);
        expect(screen.queryByLabelText('Ordenar por')).not.toBeInTheDocument();
    });
});

describe('G/P con el precio de una venta ejecutada', () => {
    it('una venta es una marca observable; una compra sola no', () => {
        expect(holdingGainKnown(holding({ quoteMissing: true, pnlBasis: 'last_sell' }))).toBe(true);
        expect(holdingGainKnown(holding({ quoteMissing: true, pnlBasis: null }))).toBe(false);
    });

    it('coste en revisión o suspensión: G/P desconocida aunque traiga coste y ganancia', () => {
        expect(holdingGainKnown(holding({ costReviewMessage: 'Divisa del coste sin verificar' }))).toBe(false);
        expect(holdingGainKnown(holding({ valuationHold: { reason: 'split', effectiveDate: null } }))).toBe(false);
        expect(holdingGainKnown(holding())).toBe(true);
    });

    it('la fila explica que la G/P es estimada y con qué fecha', () => {
        render(<PortfolioHoldings holdings={[holding({ quoteMissing: true, pnlBasis: 'last_sell', markDate: '2024-06-03' })]} userId="u" />);
        expect(screen.getAllByText(/G\/P estimada al último precio de venta/).length).toBeGreaterThan(0);
        expect(screen.getAllByText(/3 jun 2024/).length).toBeGreaterThan(0);
    });
});

describe('sortHoldings: G/P desconocida va al final, no como 0 %', () => {
    it('sin coste (G/P N/D en la fila) no se mezcla con las reales', () => {
        const list = [
            holding({ symbol: 'UP', gainPercent: 10 }),
            holding({ symbol: 'NOCOST', cost: 0, gain: 0, gainPercent: 0, avgPrice: 0 }),
            holding({ symbol: 'DOWN', gainPercent: -10 }),
            holding({ symbol: 'NOQUOTE', quoteMissing: true, gainPercent: 0 }),
        ];
        expect(sortHoldings(list, 'best').map((x) => x.symbol)).toEqual(['UP', 'DOWN', 'NOCOST', 'NOQUOTE']);
        expect(sortHoldings(list, 'worst').map((x) => x.symbol)).toEqual(['DOWN', 'UP', 'NOCOST', 'NOQUOTE']);
    });
});
