import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

// Densidad por nivel en Posiciones: el nivel guardado en Perfil debe
// cambiar de verdad esta pantalla (antes era idéntica en los tres).
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ deleteHolding: vi.fn(), refreshPortfolioHoldings: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/common/TrackedAnalysisStatus', () => ({ TrackedAnalysisStatus: () => null }));
vi.mock('@/components/common/ExtendedHoursLine', () => ({ default: () => null }));
vi.mock('@/components/common/AnalystTargetLine', () => ({ default: () => null }));
vi.mock('@/components/portfolio/HoldingSignals', () => {
    const hsState = { signals: null, fairValuesFailed: false, dcaFailed: false };
    return {
        DcaLevelChip: () => null, FairValueLine: () => null,
        useHoldingSignals: () => null, useHoldingSignalsState: () => hsState,
    };
});
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/ImportImageButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
import PortfolioHoldings from '@/components/portfolio/PortfolioHoldings';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

const holdings = [{
    symbol: 'ITX.MC', quantity: 10, avgPrice: 40, currentPrice: 52.3, valuationHold: null,
    value: 523, cost: 400, gain: 123, gainPercent: 30.75, nativeCurrency: 'EUR', baseCurrency: 'EUR',
    fxMissing: false, nativeGain: null, nativeCost: null, valueMissing: false,
    firstBuyDate: '2024-01-15', holdingDays: 400, fiscalBucket: 'largo_plazo', asOf: '2026-12-10',
}] as any[];

function renderHoldings(mode: ExperienceMode) {
    return render(
        <ExperienceModeProvider mode={mode}>
            <PortfolioHoldings holdings={holdings} userId="u" />
        </ExperienceModeProvider>,
    );
}

describe('Posiciones: densidad por nivel', () => {
    it('Simple: resumen llano con siguiente paso y sin columnas de analistas ni DCA/valor justo', () => {
        renderHoldings('principiante');
        expect(screen.getByText(/En llano: cada fila es una empresa/)).toBeInTheDocument();
        expect(screen.getByText(/Siguiente paso: pulsa el símbolo/)).toBeInTheDocument();
        expect(screen.queryByText('Obj. analistas')).toBeNull();
        expect(screen.queryByText('DCA · Valor justo')).toBeNull();
        // El dato básico sigue: valor y G/P no se ocultan en ningún nivel.
        expect(screen.getAllByText(/523,00/).length).toBeGreaterThan(0);
    });

    it('Intermedio: columnas de detalle y resumen breve sin siguiente paso', () => {
        renderHoldings('intermedio');
        expect(screen.getByText(/En llano: cada fila es una empresa/)).toBeInTheDocument();
        expect(screen.queryByText(/Siguiente paso: pulsa el símbolo/)).toBeNull();
        expect(screen.getAllByText('Obj. analistas').length).toBeGreaterThan(0);
        expect(screen.getAllByText('DCA · Valor justo').length).toBeGreaterThan(0);
    });

    it('Experto: sin resumen llano y con columnas de detalle', () => {
        renderHoldings('avanzado');
        expect(screen.queryByText(/En llano: cada fila es una empresa/)).toBeNull();
        expect(screen.getAllByText('Obj. analistas').length).toBeGreaterThan(0);
        expect(screen.getAllByText('DCA · Valor justo').length).toBeGreaterThan(0);
    });
});
