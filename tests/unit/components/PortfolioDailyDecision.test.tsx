import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import PortfolioDailyDecision from '@/components/portfolio/PortfolioDailyDecision';
import PortfolioAllocation from '@/components/portfolio/PortfolioAllocation';
import PortfolioAtAGlance from '@/components/portfolio/PortfolioAtAGlance';
import type { PortfolioHolding, PortfolioSummary } from '@/lib/actions/portfolio.actions';

function holding(overrides: Partial<PortfolioHolding> = {}): PortfolioHolding {
    return {
        symbol: 'ASTS', quantity: 10, avgPrice: 100, currentPrice: 120,
        valuationHold: null, value: 5860, cost: 1000, gain: 200, gainPercent: 20,
        nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false,
        valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null,
        nativeGain: null, nativeCost: null,
        ...overrides,
    } as PortfolioHolding;
}

function summary(overrides: Partial<PortfolioSummary> = {}): PortfolioSummary {
    return {
        // Cifra neta verificada 14-dic-2026: 9.392,73 + 200,85 − 3.870,81.
        totalValue: 5722.77, equityValue: 9392.73, cash: -3669.96, cashAssets: 200.85, marginDebt: 3870.81,
        totalCost: null, totalGain: null, totalGainPercent: null,
        holdings: [
            holding(),
            holding({ symbol: 'BN', value: 1470 }),
            holding({ symbol: 'RKLB', value: 1210 }),
            holding({ symbol: 'UBER', value: 890 }),
            holding({ symbol: 'ONDS', value: 300 }),
            holding({ symbol: 'KRKNF', value: 270 }),
            holding({ symbol: 'BABA', quantity: 0, value: 0 }),
        ],
        baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [],
        quality: {
            status: 'incomplete', positions: 7, missing_cost_positions: 0,
            position_dates: ['2026-12-11'], cash_dates: ['2026-11-27'],
            position_sources: ['ibkr_flex'], cash_sources: ['ibkr_flex'],
            cash_native: { EUR: 200.85 }, snapshots: 20, complete_snapshots: 1,
            return_observations: 0, latest_snapshot_date: '2026-12-11',
            latest_pricing_coverage: 1, cost_review_positions: 1,
            cost_unverified_positions: 0,
            twr_chain: { status: 'broken', unlinked_snapshots: 2, first_unlinked_date: '2026-10-15' },
            reasons: ['mixed_valuation_dates'],
        } as PortfolioSummary['quality'],
        dailyChange: null,
        ...overrides,
    } as PortfolioSummary;
}

describe('PortfolioDailyDecision (decisión diaria sin ruido)', () => {
    it('prioriza máx. 3 atenciones con acción y sin párrafos amarillos ni N/D', () => {
        const s = summary();
        s.holdings[0] = holding({ costReviewMessage: 'Divisa del coste de IBKR sin verificar.' });
        render(<PortfolioDailyDecision summary={s} />);
        const section = screen.getByTestId('portfolio-daily-decision');
        // La concentración no se repite en «Hoy»: la alerta de
        // PortfolioAtAGlance (justo encima en Resumen) ya la declara.
        expect(section.textContent).not.toMatch(/concentra el/);
        expect(section.textContent).toMatch(/Coste por verificar/);
        // La caja desfasada no se repite en «Hoy»: sus fechas van junto al
        // total y tras la (i) de frescura (tercera copia = ruido).
        expect(section.textContent).not.toMatch(/Caja a 27 nov 2026/);
        expect(section.querySelectorAll('li')).toHaveLength(1);
        expect(section.innerHTML).not.toContain('amber');
        expect(section.textContent).not.toContain('N/D');
        expect(section.textContent).not.toContain('Divisa del coste de IBKR sin verificar');
    });

    it('sin nada accionable dice «Sin acciones hoy» en una línea', () => {
        const s = summary({
            quality: null,
            holdings: [holding({ value: 1000 }), holding({ symbol: 'BN', value: 1000 }), holding({ symbol: 'RKLB', value: 1000 })],
        });
        render(<PortfolioDailyDecision summary={s} />);
        expect(screen.getByText('Sin acciones hoy')).toBeInTheDocument();
        expect(screen.getByTestId('portfolio-daily-decision').querySelectorAll('li')).toHaveLength(0);
    });

    it('qué ha cambiado: última foto diaria cuando es comparable', () => {
        const s = summary({
            quality: null,
            holdings: [holding({ value: 1000 }), holding({ symbol: 'BN', value: 1000 }), holding({ symbol: 'RKLB', value: 1000 })],
            dailyChange: {
                snapshotDate: '2026-12-11', previousDate: '2026-12-10',
                dailyReturn: 0.0123, amountBase: 70.5, baseCurrency: 'EUR',
                pricingCoverage: 1, netExternalFlowBase: 0, isToday: false,
            },
        });
        render(<PortfolioDailyDecision summary={s} />);
        expect(screen.getByTestId('portfolio-daily-decision').textContent).toMatch(/Última foto \(11 dic 2026\): \+1,23\s?%/);
        // Con cierre de otro día el título no se fecha «Hoy» ni el
        // «sin acciones» dice «hoy».
        expect(screen.getByText('Última sesión')).toBeInTheDocument();
        expect(screen.getByText('Sin acciones pendientes')).toBeInTheDocument();
        expect(screen.queryByText('Sin acciones hoy')).not.toBeInTheDocument();
    });
});

describe('PortfolioAllocation compacta (barras, sin donut ni huecos)', () => {
    it('pesos legibles que suman ~100 % y BABA con 0 acciones fuera', () => {
        render(<PortfolioAllocation holdings={summary().holdings} cash={200.85} baseCurrency="EUR" />);
        const legend = document.getElementById('portfolio-allocation-legend');
        expect(legend).not.toBeNull();
        expect(legend?.textContent).toMatch(/ASTS/);
        expect(legend?.textContent).toMatch(/58,6\s?%/);
        expect(legend?.textContent).toMatch(/BN/);
        expect(legend?.textContent).toMatch(/14,7\s?%/);
        expect(legend?.textContent).not.toMatch(/BABA/);
        const pcts = [...(legend?.textContent?.matchAll(/(\d+,\d)\s?%/g) ?? [])]
            .map((m) => Number(m[1].replace(',', '.')));
        expect(pcts.reduce((a, b) => a + b, 0)).toBeGreaterThan(99);
        expect(pcts.reduce((a, b) => a + b, 0)).toBeLessThan(101);
        // Sin donut grande: ninguna caja de 200/250 px.
        expect(document.body.innerHTML).not.toContain('h-[250px]');
        expect(document.body.innerHTML).not.toContain('amber');
    });
});

describe('titular de patrimonio en Cartera', () => {
    it.each([
        [true, true, true],
        [true, false, false],
        [false, true, true],
        [false, false, false],
    ] as const)('separa el total original de las partidas (margen=%s, cuadre=%s)', async (withDebt, reconciles, equality) => {
        const floatingTotal = reconciles ? 5722.77 : 5600;
        const input = withDebt
            ? summary({ totalValue: floatingTotal })
            : summary({ totalValue: floatingTotal, equityValue: 5521.92, cash: 200.85, cashAssets: 200.85, marginDebt: 0 });
        render(<PortfolioAtAGlance summary={input} tearsheet={Promise.resolve({ value: null, error: null })} />);
        const total = reconciles ? /^5\.722,77\s€$/ : /^5\.600,00\s€$/;
        expect(await screen.findByText(total)).toBeVisible();
        const parts = screen.getByTestId('portfolio-net-worth-breakdown');
        expect(parts).toHaveTextContent(/200,85\s?€/);
        if (withDebt) expect(parts).toHaveTextContent(/3\.870,81\s?€/);
        else expect(parts).not.toHaveTextContent(/deuda|3\.870,81/);
        expect(parts.textContent?.includes('=')).toBe(equality);
        if (reconciles) {
            expect(screen.queryByTestId('portfolio-reconciliation-mismatch')).not.toBeInTheDocument();
        } else {
            expect(parts).not.toHaveTextContent(/5\.600,00/);
            expect(screen.getByTestId('portfolio-reconciliation-mismatch')).toHaveTextContent(/diferencia de .*122,77/);
        }
        expect(document.body.textContent).not.toContain('N/D');
    });
});
