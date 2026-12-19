import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';

// Rendimiento de «Posiciones»: cada posición es un componente memoizado.
// Abrir/cancelar «Eliminar» o reordenar no debe volver a pintar las filas
// (antes, con 300 posiciones, cada una de esas acciones repintaba 600
// filas/tarjetas: ~300 ms por clic en el banco).
const h = vi.hoisted(() => ({ logo: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ deleteHolding: vi.fn(), refreshPortfolioHoldings: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: ({ ticker }: { ticker: string }) => { h.logo(ticker); return null; } }));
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
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/ImportImageButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
import PortfolioHoldings from '@/components/portfolio/PortfolioHoldings';

const holdings = Array.from({ length: 12 }, (_, i) => ({
    symbol: `S${String(i).padStart(2, '0')}`, quantity: 10, avgPrice: 100, currentPrice: 100 + i * 10, valuationHold: null,
    value: 1000 + i * 100, cost: 1000, gain: i * 100, gainPercent: i * 10, nativeCurrency: 'EUR', baseCurrency: 'EUR',
    fxMissing: false, nativeGain: null, nativeCost: null, valueMissing: false,
    firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo',
})) as any[];
const order = () => within(screen.getByRole('table')).getAllByRole('row').slice(1).map((row) => row.querySelector('td')?.textContent ?? '');

describe('Posiciones: render por fila', () => {
    it('abrir y cancelar «Eliminar» no repinta ninguna posición', () => {
        render(<PortfolioHoldings holdings={holdings} userId="u" />);
        // 12 tarjetas móviles + 12 filas de escritorio.
        expect(h.logo).toHaveBeenCalledTimes(24);
        h.logo.mockClear();
        fireEvent.click(screen.getAllByRole('button', { name: /S05/ })[0]);
        fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
        expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument();
        expect(h.logo).not.toHaveBeenCalled();
    });

    it('reordenar cambia el orden sin repintar las filas', () => {
        render(<PortfolioHoldings holdings={holdings} userId="u" />);
        expect(order()[0]).toContain('S11');
        h.logo.mockClear();
        fireEvent.change(screen.getByRole('combobox'), { target: { value: 'symbol' } });
        expect(order()[0]).toContain('S00');
        expect(order()[11]).toContain('S11');
        expect(h.logo).not.toHaveBeenCalled();
    });
});

describe('Posiciones: coste guardado sin verificar', () => {
    it('muestra el coste medio y la G/P nativa etiquetados, no N/D', () => {
        const unverified = [{
            symbol: 'BABA', quantity: 6.0572, avgPrice: 0, avgPriceUnverified: 108.4,
            nativeCostUnverified: 656.58, nativeGainUnverified: 143.42,
            currentPrice: 132.08, valuationHold: null, value: 800, cost: 0, gain: 0, gainPercent: 0,
            nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: null, nativeCost: null,
            valueMissing: false, firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo',
            costReviewMessage: 'Divisa del coste de IBKR sin verificar.',
        }] as any[];
        render(<PortfolioHoldings holdings={unverified} userId="u" />);
        // Coste medio guardado (tarjeta móvil + fila de escritorio).
        expect(screen.getAllByText(/108,40/)).toHaveLength(2);
        // G/P nativa con el coste guardado (tarjeta + fila).
        expect(screen.getAllByText(/143,42/)).toHaveLength(2);
        expect(screen.getAllByText(/sin verificar/).length).toBeGreaterThanOrEqual(4);
    });
});

describe('Posiciones: tarjeta sin cotización', () => {
    it('dice por qué no hay precio/valor y que no entra en el total, en vez de guiones mudos', () => {
        const sinCotizacion = [{
            symbol: 'NORTE', name: 'Norte Robotics', quantity: 100, avgPrice: 2, currentPrice: null,
            valuationHold: null, value: null, cost: 200, gain: null, gainPercent: null,
            nativeCurrency: 'CAD', baseCurrency: 'EUR', fxMissing: false, quoteMissing: true,
            nativeGain: null, nativeCost: null, valueMissing: true,
            firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo',
        }] as any[];
        render(<PortfolioHoldings holdings={sinCotizacion} userId="u" />);
        expect(screen.getByTestId('holding-no-quote-notice')).toHaveTextContent(/Sin cotización actual/);
        expect(screen.getByTestId('holding-no-quote-notice')).toHaveTextContent(/no entra en el total valorado/);
    });

    it('con cotización y valor no pinta el aviso', () => {
        const conValor = [{
            symbol: 'ITX.MC', quantity: 10, avgPrice: 40, currentPrice: 52.3, valuationHold: null,
            value: 523, cost: 400, gain: 123, gainPercent: 30.75, nativeCurrency: 'EUR', baseCurrency: 'EUR',
            fxMissing: false, nativeGain: null, nativeCost: null, valueMissing: false,
            firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo',
        }] as any[];
        render(<PortfolioHoldings holdings={conValor} userId="u" />);
        expect(screen.queryByTestId('holding-no-quote-notice')).not.toBeInTheDocument();
        expect(screen.queryByTestId('holding-no-fx-notice')).not.toBeInTheDocument();
    });
});

describe('Posiciones: fecha del precio por posición', () => {
    const base = {
        symbol: 'ITX.MC', quantity: 10, avgPrice: 40, currentPrice: 52.3, valuationHold: null,
        value: 523, cost: 400, gain: 123, gainPercent: 30.75, nativeCurrency: 'EUR', baseCurrency: 'EUR',
        fxMissing: false, nativeGain: null, nativeCost: null, valueMissing: false,
        firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo',
    };
    it('fecha la valoración de la posición en tarjeta y fila', () => {
        render(<PortfolioHoldings holdings={[{ ...base, asOf: '2026-12-10' }] as any[]} userId="u" />);
        // Tarjeta móvil + fila de escritorio, mismo dato fechado.
        expect(screen.getAllByText(/precio de/).length).toBe(2);
        expect(screen.queryByText(/precio sin fecha/)).not.toBeInTheDocument();
    });
    it('precio sin fecha se declara, no se calla', () => {
        render(<PortfolioHoldings holdings={[{ ...base, asOf: null }] as any[]} userId="u" />);
        expect(screen.getAllByText(/precio sin fecha/).length).toBe(2);
    });
});
