import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import type { PortfolioTearsheet as Sheet } from '@/lib/actions/portfolio.actions';
import { LocaleProvider } from '@/lib/i18n/client';

function sheet(qualification: Sheet['qualification'], snapshot = '2026-09-04'): Sheet {
    return {
        status: 'ok',
        metrics: {
            status: 'ok', n_observations: 2, cumulative_return: 0.0302,
            sharpe: null, sortino: null, max_drawdown: 0, win_rate: 1,
            best_day: 0.02, worst_day: 0.01, periods_per_year: 252,
        },
        exposure: { n_positions: 12, snapshot_date: snapshot } as NonNullable<Sheet['exposure']>,
        trace: { method: 'tearsheet_numpy_pandas_v1', n_snapshots: 4, n_returns: 2 },
        qualification,
    };
}

// Base, +1 %, +2 %, hueco: la última valoración existe, pero no hay retorno para ese día.
const gap = { continuous: false, series_breaks: 1, excluded_returns: 0, start_date: '2026-09-01', end_date: '2026-09-03' };

describe('Historial: corte de la rentabilidad y foto de posiciones', () => {
    it('mantiene ambas fechas sin extender la rentabilidad a la última foto', () => {
        render(<PortfolioTearsheet tearsheet={sheet(gap)} userId="fixture" />);
        const summary = screen.getByText(/Ret\. acumulado/);
        expect(summary).toHaveTextContent(/3,02\s?%/);
        expect(summary).toHaveTextContent('solo del 1 sept 2026 al 3 sept 2026');
        expect(summary).toHaveTextContent('12 posiciones (datos hasta el 4 sept 2026)');
        expect(summary.compareDocumentPosition(screen.getByTestId('twr-rebuild-section')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('no repite la última fecha en una serie continua', () => {
        render(<PortfolioTearsheet tearsheet={sheet({ ...gap, continuous: true, series_breaks: 0 }, gap.end_date)} />);
        const summary = screen.getByText(/Ret\. acumulado/);
        expect(summary).toHaveTextContent('Rentabilidad hasta el 3 sept 2026');
        expect(summary.textContent?.match(/3 sept 2026/g)).toHaveLength(1);
        expect(summary).not.toHaveTextContent(/huecos/i);
    });

    it('si el hueco queda antes del tramo, indica el tramo sin duplicar la fecha de posiciones', () => {
        render(<PortfolioTearsheet tearsheet={sheet({ ...gap, excluded_returns: 2 }, gap.end_date)} />);
        const summary = screen.getByText(/Ret\. acumulado/);
        expect(summary).toHaveTextContent('solo del 1 sept 2026 al 3 sept 2026');
        expect(summary.textContent?.match(/3 sept 2026/g)).toHaveLength(1);
    });

    it('no deduce el corte a partir de la exposición si no viene el tramo', () => {
        render(<PortfolioTearsheet tearsheet={sheet(null)} />);
        const summary = screen.getByText(/Ret\. acumulado/);
        expect(summary).toHaveTextContent('12 posiciones (datos hasta el 4 sept 2026)');
        expect(summary).not.toHaveTextContent(/Rentabilidad hasta el|solo del/);
    });

    it('conserva el período aunque no se conozcan las posiciones y traduce la limitación', () => {
        render(<LocaleProvider locale="en"><PortfolioTearsheet tearsheet={{ ...sheet(gap), exposure: null }} /></LocaleProvider>);
        const summary = screen.getByText(/Cum\. return/);
        expect(summary).toHaveTextContent('only from Sep 1, 2026 to Sep 3, 2026');
        expect(summary).not.toHaveTextContent('positions');
    });

    it('sin cartera no afirma que haya valoraciones que reconstruir', () => {
        render(<PortfolioTearsheet tearsheet={{ status: 'no_portfolio', exposure: null, metrics: null, qualification: null, trace: { method: 'tearsheet_numpy_pandas_v1' } }} userId="fixture" />);
        expect(screen.getByText(/No hay retornos suficientes/)).toBeVisible();
        expect(screen.queryByTestId('twr-rebuild-section')).not.toBeInTheDocument();
    });
});
