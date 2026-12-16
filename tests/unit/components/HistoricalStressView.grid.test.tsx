/**
 * A 768px (md) las tarjetas de estrés iban a 3 columnas de ~155 px y los
 * valores nowrap de «Recuperación desde el pico» rebosaban la tarjeta y
 * la ventana (scrollW 805 > 768). La rejilla debe ser 2 columnas en md y
 * reservar las 3 columnas para xl, donde la tarjeta ya cabe.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import HistoricalStressView from '@/components/historical-stress/HistoricalStressView';
import { LocaleProvider } from '@/lib/i18n/client';
import type { HistoricalStressReport, StressWindow } from '@/types/historical-stress';

const window2008: StressWindow = {
    year: 2008,
    status: 'calculated',
    return: -0.569,
    max_drawdown: -0.594,
    peak_date: '2007-12-31',
    trough_date: '2008-11-20',
    start_date: '2007-12-31',
    end_date: '2008-12-31',
    observations: 253,
    recovery_date: '2023-06-02',
    recovery_days: 515,
    recovery_status: 'recovered',
    last_observation: '2023-06-02',
};

const report: HistoricalStressReport = {
    generated_at: '2026-10-28T00:00:00Z',
    mode: 'portfolio',
    data_kind: 'adjusted_close',
    portfolio: [window2008],
    companies: [{
        ticker: 'AAPL',
        weight: 0.5,
        weight_as_of: '2026-10-01',
        source: 'Yahoo Finance',
        source_url: null,
        fetched_at: '2026-10-28',
        currency: 'USD',
        windows: [window2008],
    }],
};

describe('HistoricalStressView: rejilla de tarjetas', () => {
    it('2 columnas en md y 3 solo desde xl (tanto cartera como compañía)', () => {
        const { container } = render(<HistoricalStressView report={report} />);
        const grids = Array.from(container.querySelectorAll('div.grid'));
        expect(grids.length).toBeGreaterThanOrEqual(2);
        for (const grid of grids) {
            expect(grid.className).toContain('md:grid-cols-2');
            expect(grid.className).toContain('xl:grid-cols-3');
            expect(grid.className).not.toContain('md:grid-cols-3');
        }
    });

    it('fetched_at nulo (proveedor caído): «Consultado Sin datos», nunca una fecha inventada', () => {
        // fix11 backend: sin datos obtenidos fetched_at llega null; la ficha lo
        // declara «Sin datos» en vez de pintar una fecha que no hubo.
        const caido: HistoricalStressReport = {
            ...report,
            companies: [{ ...report.companies[0], fetched_at: null }],
        };
        const { container } = render(<HistoricalStressView report={caido} />);
        expect(container.textContent).toContain('Consultado Sin datos');
        const { container: ok } = render(<HistoricalStressView report={report} />);
        expect(ok.textContent).toContain('Consultado');
        expect(ok.textContent).not.toContain('Consultado Sin datos');
    });
});

describe('HistoricalStressView: atribución por posición', () => {
    it('qué posiciones explican el año y las contribuciones suman el retorno', () => {
        const withAttribution: HistoricalStressReport = {
            ...report,
            companies: [],
            portfolio: [{
                ...window2008, return: -0.2,
                attribution: {
                    base_date: '2007-12-31', end_date: '2008-12-31',
                    contributions: [
                        { ticker: 'AAA', weight: 0.6, return: -0.5, contribution: -0.3, label: 'INFERIDO' },
                        { ticker: 'BBB', weight: 0.4, return: 0.25, contribution: 0.1, label: 'INFERIDO' },
                    ],
                    sum_contributions: -0.2, portfolio_return: -0.2, difference: 0,
                    complete: true, sin_datos: [], assumption: 'current_weights_buy_and_hold',
                },
            }],
        };
        render(<HistoricalStressView report={withAttribution} />);
        expect(screen.getByText(/Qué posiciones explican el año/)).toBeTruthy();
        expect(screen.getByText(/AAA/)).toBeTruthy();
        expect(screen.getByText(/Las contribuciones suman/)).toBeTruthy();
    });
});

it('no oculta una compañía al actualizar un informe que estaba en otra página', () => {
    const companies = Array.from({ length: 6 }, (_, index) => ({ ...report.companies[0], ticker: `TEST${index}` }));
    const { rerender } = render(<HistoricalStressView report={{ ...report, companies }} />);
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(screen.getByRole('region', { name: 'TEST5' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();

    rerender(<HistoricalStressView report={{ ...report, mode: 'company', companies: [companies[1]] }} />);
    expect(screen.getByRole('region', { name: 'TEST1' })).toBeVisible();
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('un fallo del proveedor no se presenta como un retorno cero', () => {
    render(<HistoricalStressView report={{
        ...report, mode: 'company', companies: [{
            ...report.companies[0], weight: null, fetched_at: null,
            windows: [{ year: 2008, status: 'SIN_DATOS', reason: 'provider_error' }],
        }],
    }} />);
    expect(screen.getByText(/El proveedor no respondió/)).toBeVisible();
    expect(screen.queryByText('Retorno del año')).not.toBeInTheDocument();
});

describe('Estrés: cobertura de las posiciones y pesos', () => {
    it.each([
        ['es', 'Posiciones cortas no admitidas: SHORT', 'Sin valoración: HELD', 'Divisas base distintas: AAA, BBB'],
        ['en', 'Short positions not supported: SHORT', 'Missing valuation: HELD', 'Different base currencies: AAA, BBB'],
    ] as const)('explica el bloqueo una vez sin culpar al histórico ni a la bolsa (%s)', (locale, short, held, mixed) => {
        const blocked: HistoricalStressReport = {
            ...report,
            weight_issues: { short_positions: ['SHORT'], missing_valuations: ['HELD'], mixed_bases: ['AAA', 'BBB'] },
            portfolio: [2008, 2020, 2022].map(year => ({
                year, status: 'SIN_DATOS', reason: 'incomplete_portfolio', missing_tickers: ['AAA', 'BBB', 'SHORT', 'HELD'],
            })),
            companies: [
                { ...report.companies[0], ticker: 'AAA', weight: null, weight_as_of: null },
                { ...report.companies[0], ticker: 'SHORT', weight: null, weight_as_of: null,
                    windows: [{ year: 2008, status: 'SIN_DATOS', reason: 'short_position' }] },
            ],
        };
        render(<LocaleProvider locale={locale}><HistoricalStressView report={blocked} /></LocaleProvider>);
        expect(screen.getByText(short)).toBeVisible();
        expect(screen.getByText(held)).toBeVisible();
        expect(screen.getByText(mixed)).toBeVisible();
        expect(screen.getByRole('region', { name: 'AAA' })).toHaveTextContent('2008');
        expect(screen.queryByText(/Sin histórico suficiente|Not enough history|símbolo seguro|safe symbol/i)).toBeNull();
        expect(screen.queryByText(/Histórico o valoración incompletos|Incomplete history or valuation/)).toBeNull();
    });
});

it('no trata una cartera solo de cortos como vacía ni le atribuye una consulta a Yahoo', () => {
    render(<HistoricalStressView report={{
        ...report,
        weight_issues: { short_positions: ['SHORT'] },
        portfolio: [{ year: 2008, status: 'SIN_DATOS', reason: 'incomplete_portfolio', missing_tickers: ['SHORT'] }],
        companies: [{ ...report.companies[0], ticker: 'SHORT', weight: null, weight_as_of: null,
            windows: [{ year: 2008, status: 'SIN_DATOS', reason: 'short_position' }] }],
    }} />);
    expect(screen.getByText('Posiciones cortas no admitidas: SHORT')).toBeVisible();
    expect(screen.queryByText(/Sin posiciones de renta variable|Yahoo Finance ·|Consultado/)).toBeNull();
});
