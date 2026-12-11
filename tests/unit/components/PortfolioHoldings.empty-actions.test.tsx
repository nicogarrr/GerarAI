import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/common/TrackedAnalysisStatus', () => ({ TrackedAnalysisStatus: () => null }));
vi.mock('@/components/common/ExtendedHoursLine', () => ({ default: () => null }));
vi.mock('@/components/common/AnalystTargetLine', () => ({ default: () => null }));
// useHoldingSignalsState devuelve un objeto ESTABLE (el componente memoiza filas
// por su resultado): una constante en el mock, no un literal por llamada.
const hsState = { get: () => ({ values: null, fairValueFailed: false, dcaFailed: false }) };
vi.mock('@/components/portfolio/HoldingSignals', () => ({
    DcaLevelChip: () => null, FairValueLine: () => null, useHoldingSignals: () => null,
    useHoldingSignalsState: () => hsState,
}));
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => <span>import-ibkr</span> }));
vi.mock('@/components/portfolio/ImportImageButton', () => ({ default: () => <span>import-image</span> }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => <span>add-tx</span> }));
import PortfolioHoldings from '@/components/portfolio/PortfolioHoldings';

describe('cartera vacía: primer paso para un usuario nuevo', () => {
    it('el estado vacío ofrece las vías de importación (IBKR e imagen); el alta manual vive solo en la cabecera', () => {
        render(<PortfolioHoldings holdings={[]} userId="u" />);
        const box = screen.getByText('No tienes posiciones abiertas').parentElement as HTMLElement;
        expect(within(box).getByText('import-ibkr')).toBeInTheDocument();
        expect(within(box).getByText('import-image')).toBeInTheDocument();
        // El alta manual se trasladó a la cabecera de PortfolioTabs para que
        // exista desde cualquier pestaña (antes el «Resumen» con cartera
        // vacía era un callejón sin salida). Aquí no debe quedar otro CTA.
        expect(within(box).queryByText('add-tx')).toBeNull();
    });

    it('con posiciones no se pinta el estado vacío', () => {
        const h = [{ symbol: 'ZZQX', quantity: 1, averagePrice: 10, currentPrice: 12, currency: 'EUR', quoteMissing: false }] as never;
        render(<PortfolioHoldings holdings={h} userId="u" />);
        expect(screen.queryByText('No tienes posiciones abiertas')).not.toBeInTheDocument();
    });
});
