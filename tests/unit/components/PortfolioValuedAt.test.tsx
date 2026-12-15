import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import PortfolioSummary from '@/components/portfolio/PortfolioSummary';
import { PortfolioValueBreakdown } from '@/components/portfolio/PortfolioValueBreakdown';
import type { PortfolioSummary as Summary } from '@/lib/actions/portfolio.actions';

const holding = {
    symbol: 'AAPL', quantity: 10, avgPrice: 100, currentPrice: 120, valuationHold: null, value: 1200, cost: 1000, gain: 200,
    gainPercent: 20, nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: 200, nativeCost: 1000,
    valueMissing: false, firstBuyDate: '2025-01-02', holdingDays: 300, fiscalBucket: 'corto_plazo',
} as Summary['holdings'][number];

const summary = (over: Partial<Summary> = {}): Summary => ({
    totalValue: 1700, totalCost: 1000, totalGain: 200, totalGainPercent: 20, holdings: [holding], equityValue: 1200,
    cash: 500, baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [], ...over,
});

describe('el total de cartera lleva la hora de su valoración (Inicio y Cartera)', () => {
    it('Inicio y Cartera rotulan el mismo total con el mismo instante', () => {
        const s = summary({ valuedAt: '2026-12-03T17:57:33+00:00' });
        const { unmount } = render(<PortfolioSummary summary={s} />);
        const cartera = screen.getByTestId('portfolio-valued-at').textContent;
        unmount();
        render(<PortfolioValueBreakdown summary={s} />);
        const inicio = screen.getByTestId('portfolio-valued-at').textContent;
        // El instante es del cálculo, no de la foto caja/posiciones: rotularlo
        // «Valorado a hoy» mezclaba tres fechas en Inicio (15/14/11-12).
        expect(cartera).toMatch(/^Cálculo hecho a .* \(no es la fecha de la foto\)/);
        expect(inicio).toBe(cartera);
    });

    it('dos valoraciones distintas del mismo total se distinguen por su hora', () => {
        const { unmount } = render(<PortfolioValueBreakdown summary={summary({ totalValue: 1700, valuedAt: '2026-12-03T17:30:00+00:00' })} />);
        const a = screen.getByTestId('portfolio-valued-at').textContent;
        unmount();
        render(<PortfolioValueBreakdown summary={summary({ totalValue: 1773, valuedAt: '2026-12-03T17:45:00+00:00' })} />);
        const b = screen.getByTestId('portfolio-valued-at').textContent;
        expect(a).not.toBe(b);
    });

    it('sin instante no se inventa uno', () => {
        render(<PortfolioValueBreakdown summary={summary()} />);
        expect(screen.queryByTestId('portfolio-valued-at')).toBeNull();
    });

    it('sin posiciones ni caja Cartera no rotula un total que es N/D', () => {
        render(<PortfolioSummary summary={summary({ holdings: [], equityValue: 0, cash: 0, totalValue: 0, valuedAt: '2026-12-03T17:57:33+00:00' })} />);
        expect(screen.queryByTestId('portfolio-valued-at')).toBeNull();
    });
});
