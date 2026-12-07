import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));
vi.mock('@/components/common/TrackedAnalysisStatus', () => ({ TrackedAnalysisStatus: () => null }));
vi.mock('@/components/common/ExtendedHoursLine', () => ({ default: () => null }));
vi.mock('@/components/common/AnalystTargetLine', () => ({ default: () => null }));
vi.mock('@/components/portfolio/HoldingSignals', () => ({
    DcaLevelChip: () => null, FairValueLine: () => null, useHoldingSignals: () => null,
}));
vi.mock('@/components/portfolio/ImportIBKRButton', () => ({ default: () => <span>import-ibkr</span> }));
vi.mock('@/components/portfolio/ImportImageButton', () => ({ default: () => <span>import-image</span> }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => <span>add-tx</span> }));
import PortfolioHoldings from '@/components/portfolio/PortfolioHoldings';

describe('cartera vacía: primer paso para un usuario nuevo', () => {
    it('el estado vacío ofrece las tres vías de alta: movimiento, IBKR e imagen', () => {
        render(<PortfolioHoldings holdings={[]} userId="u" />);
        const box = screen.getByText('No tienes posiciones abiertas').parentElement as HTMLElement;
        expect(within(box).getByText('add-tx')).toBeInTheDocument();
        expect(within(box).getByText('import-ibkr')).toBeInTheDocument();
        expect(within(box).getByText('import-image')).toBeInTheDocument();
    });

    it('con posiciones no se pinta el estado vacío', () => {
        const h = [{ symbol: 'ZZQX', quantity: 1, averagePrice: 10, currentPrice: 12, currency: 'EUR', quoteMissing: false }] as never;
        render(<PortfolioHoldings holdings={h} userId="u" />);
        expect(screen.queryByText('No tienes posiciones abiertas')).not.toBeInTheDocument();
    });
});
