/**
 * Ruido visual de Cartera (orden de Nicolás, 14-dic-2026):
 * - Patrimonio: los *_pct del backend ya van en unidades de porcentaje;
 *   pintarlos como razón los multiplicaba por 100 (liquidez 351 %,
 *   mayor peso 9614 %). Sin dato no hay tarjeta ni «N/D».
 * - Valoración de posiciones: sin «No evaluable» en grande ni claves
 *   internas crudas; el motivo vive plegado/tras la (i).
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/portfolio.actions', () => ({
    getPortfolioWealth: vi.fn(),
}));

import PortfolioWealth from '@/components/portfolio/PortfolioWealth';
import { ValuationSummaryCard } from '@/components/research/ValuationSummaryGrid';
import { readableMissingReason } from '@/lib/research/missing-reason';
import type { PortfolioWealth as WealthData } from '@/lib/actions/portfolio.actions';
import type { ValuationSummary } from '@/lib/research/valuation-summary';

function wealth(over: Record<string, unknown> = {}): WealthData {
    return {
        as_of: '2026-12-14',
        base_currency: 'EUR',
        label: '',
        disclaimer: '',
        wealth: {
            complete: true,
            equity_base: 5500,
            cash_assets_base: 200,
            margin_debt_base: 0,
            net_worth_base: 5700,
            liquidity_pct: 3.51,
            positions_count: 2,
            brokers_count: 1,
            multi_broker_tickers: [],
            concentration: { hhi: 0.93, effective_positions: 1.1, top_1_weight_pct: 96.14, top_5_weight_pct: 100 },
            by_broker: [{ label: 'IBKR', value_base: 5700, weight_pct: 100 }],
            by_currency: [],
            by_sector: [],
            note: '',
            ...over,
        },
        consolidated_positions: [{
            ticker: 'ASTS', name: null, sector: null, quantity: 10,
            value_base: 5288, unrealized_base: null, weight_pct: 92.77, brokers: [],
        }],
        excluded_positions: [],
        rebalance: { status: 'sin_objetivos', trades: [] },
        income_forecast: {
            months: [], monthly_dividends_base: [], monthly_interest_base: null,
            cash_without_known_rate: [], scenarios: {}, dividend_complete: true, note: '',
        },
        decisions: { status: 'ok', items: [], by_currency: [] },
    } as unknown as WealthData;
}

describe('Patrimonio: porcentajes sin ×100 y sin N/D', () => {
    it('liquidez 3,51 % y mayor peso 96,1 %, no 351 % ni 9614 %', () => {
        const { container } = render(<PortfolioWealth initial={wealth()} />);
        const text = container.textContent ?? '';
        expect(text).toMatch(/3,5\s?%/);
        expect(text).toMatch(/96,1\s?%/);
        expect(text).toMatch(/92,8\s?%/);
        expect(text).not.toMatch(/351|9\.?614|N\/D/);
    });

    it('sin liquidez conocida la tarjeta desaparece en vez de decir N/D', () => {
        render(<PortfolioWealth initial={wealth({ liquidity_pct: null })} />);
        expect(screen.queryByText('Liquidez')).not.toBeInTheDocument();
        expect(screen.queryByText(/N\/D/)).not.toBeInTheDocument();
    });
});

describe('claves internas crudas fuera del motivo', () => {
    it('humaniza la clave en mitad de frase y en la cola «faltan»', () => {
        expect(readableMissingReason('Falta el supuesto holding_company_discount para valorar.'))
            .toBe('Falta el supuesto descuento de holding para valorar.');
        expect(readableMissingReason('Sin valor justo: faltan net_debt, holding_company_discount.'))
            .toBe('Sin valor justo: faltan deuda neta y descuento de holding.');
    });
});

describe('tarjeta de valoración sin dato (cartera)', () => {
    const item: ValuationSummary = {
        ticker: 'DEMO',
        fair_value: {
            value: null, currency: 'USD', label: null, as_of: null,
            publishable: false, stale: false,
            reason: 'Sin valor justo: faltan holding_company_discount.',
        },
        reverse_dcf: { status: 'not_evaluable', required_revenue_growth: null, as_of: null, source: '', market_price: null, model_version_id: null, reason: 'Falta net_debt.' },
        health: {
            status: 'not_evaluable', notice: '', period_end: null,
            piotroski: { score: null, evaluated: 0, total: 9, methodology_url: 'https://example.com/p', signals: [] },
            altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', reason: null, methodology_url: 'https://example.com/z' },
        },
    } as unknown as ValuationSummary;

    it('fila discreta sin «No evaluable» ni clave cruda; motivo legible plegado', () => {
        const { container } = render(
            <ValuationSummaryCard item={item} quote={{ symbol: 'DEMO', price: 80, currency: 'USD' }} />,
        );
        expect(screen.getByTestId('valuation-card-empty')).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/No evaluable|holding_company_discount|net_debt/);
        expect(screen.getByText(/descuento de holding/)).toBeInTheDocument();
    });
});
