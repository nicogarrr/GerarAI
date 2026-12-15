/**
 * Componente (#6870, auditor 6): PortfolioTearsheet OCULTA Sharpe, caída
 * máxima y ratio de acierto con menos de 30 sesiones y muestra la nota con
 * n y min.
 *
 * El bug: con 2 sesiones se pintaban Sharpe/drawdown sin sentido
 * estadístico (y el acierto era 0 % o 100 %). La propiedad de
 * hasEnoughRiskHistory cubre el guard; este test fija el COMPORTAMIENTO
 * VISIBLE del componente:
 *
 * - n < 30 (bordes 2 y 29): ni Sharpe, ni drawdown ni acierto muestran
 *   cifra; la nota «historial insuficiente» aparece con n y min = 30.
 * - n >= 30 (borde 30): las cifras se pintan y la nota desaparece.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Las traducciones se devuelven como clave + params serializados para poder
// afirmar n y min sin depender del copy.
const { translate } = vi.hoisted(() => ({
    translate: (key: string, params?: Record<string, unknown>) =>
        params ? `${key} ${JSON.stringify(params)}` : key,
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => translate,
    useFormat: () => ({
        formatNumber: (v: number | null) => `N(${v})`,
        formatPercent: (v: number | null) => `P(${v})`,
        formatDate: (d: string) => `D(${d})`,
    }),
}));

import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import type { PortfolioTearsheet as Tearsheet } from '@/lib/actions/portfolio.actions';

function tearsheetWith(n: number, snapshots = n): Tearsheet {
    return {
        metrics: {
            n_observations: n,
            sharpe: 1.23,
            max_drawdown: -0.1346,
            win_rate: 0.5647,
            cumulative_return: 0.42,
            best_day: 0.05,
            worst_day: -0.04,
        },
        exposure: null,
        trace: { n_snapshots: snapshots },
    } as unknown as Tearsheet;
}

describe('PortfolioTearsheet con historial insuficiente (#6870)', () => {
    it.each([2, 29])('con %i sesiones oculta Sharpe, drawdown y acierto y muestra la nota con n y min', (n) => {
        render(<PortfolioTearsheet tearsheet={tearsheetWith(n)} />);
        // Ni la cifra de Sharpe, ni la del drawdown ni la del acierto se pintan.
        expect(screen.queryByText('N(1.23)')).not.toBeInTheDocument();
        expect(screen.queryByText('P(-0.1346)')).not.toBeInTheDocument();
        expect(screen.queryByText('P(0.5647)')).not.toBeInTheDocument();
        // Sin cajas «N/D» ocupando la pantalla: ni etiquetas ni marcador.
        expect(screen.queryAllByText('common.na')).toHaveLength(0);
        expect(screen.queryByText('Sharpe')).not.toBeInTheDocument();
        // La nota explica cuantas sesiones hay y el minimo exigido.
        const note = screen.getByTestId('tearsheet-insufficient-history');
        expect(note).toHaveTextContent('portfolio.tearsheetExtra.insufficientNote');
        expect(note).toHaveTextContent(`"n":${n}`);
        expect(note).toHaveTextContent('"min":30');
    });

    it('con 30 valoraciones y 2 retornos muestra 2 de 30, no el progreso completo (#9069)', () => {
        render(<PortfolioTearsheet tearsheet={tearsheetWith(2, 30)} />);

        const progress = screen.getByRole('progressbar');
        expect(progress).toHaveAttribute('aria-valuenow', '2');
        expect(progress).toHaveAttribute('aria-valuemax', '30');
        expect(progress).toHaveAccessibleName('portfolio.tearsheetExtra.historyProgress {"n":2,"min":30}');
        expect(screen.getByTestId('tearsheet-history-progress')).toHaveTextContent(
            'portfolio.tearsheetExtra.historyProgress {"n":2,"min":30}',
        );
        expect(screen.getByTestId('tearsheet-insufficient-history')).toHaveTextContent('"n":30,"returns":2,"min":30');
        expect(screen.queryByText('Sharpe')).not.toBeInTheDocument();
    });

    it.each([30, 100])('con %i sesiones pinta las cifras y no hay nota', (n) => {
        render(<PortfolioTearsheet tearsheet={tearsheetWith(n)} />);
        expect(screen.getByText('N(1.23)')).toBeInTheDocument();
        expect(screen.getByText('P(-0.1346)')).toBeInTheDocument();
        expect(screen.getByText('P(0.5647)')).toBeInTheDocument();
        expect(screen.queryByTestId('tearsheet-insufficient-history')).not.toBeInTheDocument();
    });
});

describe('PortfolioTearsheet con error de carga (#7797)', () => {
    // Un fallo del fetch de riesgo NO es «historial insuficiente»: el panel
    // del stream pierde result.error y la tarjeta mentia el estado.
    it('con loadError muestra fallo de carga, no historial insuficiente ni metricas', () => {
        render(<PortfolioTearsheet tearsheet={tearsheetWith(2)} loadError="boom" />);
        expect(screen.getByTestId('tearsheet-load-error')).toHaveTextContent(
            'portfolio.tearsheetExtra.loadError',
        );
        expect(screen.queryByText('portfolio.tearsheetExtra.noData')).not.toBeInTheDocument();
        expect(screen.queryAllByText('common.na')).toHaveLength(0);
        expect(screen.queryByTestId('tearsheet-insufficient-history')).not.toBeInTheDocument();
        expect(screen.queryByText('N(1.23)')).not.toBeInTheDocument();
    });

    it('sin error y sin datos mantiene el mensaje de historial insuficiente', () => {
        render(<PortfolioTearsheet tearsheet={null} loadError={null} />);
        expect(screen.getByText('portfolio.tearsheetExtra.noData')).toBeInTheDocument();
        expect(screen.queryByTestId('tearsheet-load-error')).not.toBeInTheDocument();
    });
});
