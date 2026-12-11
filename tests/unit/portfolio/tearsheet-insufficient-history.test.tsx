import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';

import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistory } from '@/lib/portfolio/risk-history';

const make = (n: number, snapshots: number | null = n): any => ({
    status: 'ok', exposure: null, qualification: null, trace: snapshots === null ? {} : { n_snapshots: snapshots },
    metrics: { sharpe: -5.55, max_drawdown: -0.0125, win_rate: 0.5, n_observations: n, cumulative_return: 0.01, best_day: 0.01, worst_day: -0.01 },
});

describe('hasEnoughRiskHistory', () => {
    it('umbral de 30 sesiones, sin datos o no finito = insuficiente', () => {
        expect(MIN_SESSIONS_FOR_RISK_STATS).toBe(30);
        expect(hasEnoughRiskHistory(29)).toBe(false);
        expect(hasEnoughRiskHistory(30)).toBe(true);
        expect(hasEnoughRiskHistory(null)).toBe(false);
        expect(hasEnoughRiskHistory(undefined)).toBe(false);
        expect(hasEnoughRiskHistory(Number.NaN)).toBe(false);
    });
});

describe('PortfolioTearsheet con poco historial', () => {
    it('2 sesiones: no pinta Sharpe ni caída máxima, dice historial insuficiente y cuántas sesiones hay', () => {
        const { container, getByTestId } = render(<PortfolioTearsheet tearsheet={make(2)} />);
        expect(container.textContent).not.toContain('-5,55');
        expect(container.textContent).not.toContain('-1,25');
        // Sharpe, caída máxima y ratio de acierto ocultos: tres marcas.
        expect(container.textContent?.match(/N\/D/g)?.length).toBe(3);
        const note = getByTestId('tearsheet-insufficient-history').textContent ?? '';
        expect(note).toContain('30 sesiones');
        expect(note).toContain('Ahora hay 2 instantáneas');
    });
    it('sin recuento de instantáneas no presenta los retornos como sesiones', () => {
        const view = render(<PortfolioTearsheet tearsheet={make(40, null)} />);
        expect(view.getByTestId('tearsheet-insufficient-history')).toHaveTextContent('No se conoce el número de instantáneas');
        expect(view.container).toHaveTextContent('40 observaciones de rentabilidad');
        expect(view.container).not.toHaveTextContent('40 sesiones');
    });
    it('29 sigue oculto; 30 muestra las cifras y no la nota', () => {
        const low = render(<PortfolioTearsheet tearsheet={make(29)} />);
        expect(low.container.textContent).not.toContain('-5,55');
        low.unmount();
        const ok = render(<PortfolioTearsheet tearsheet={make(30)} />);
        expect(ok.container.textContent).toContain('-5,55');
        expect(ok.container.textContent).toContain('-1,25');
        expect(ok.container.textContent).not.toContain('Historial insuficiente');
        expect(ok.queryByTestId('tearsheet-insufficient-history')).toBeNull();
    });
});
