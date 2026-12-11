/**
 * A11 (vivo 11-dic): el «peor día» del Historial se pintaba «3,00 %» sin
 * signo. Con solo 2 retornos, ambos en positivo, ese peor día fue una
 * GANANCIA del 3 % (1,0488 × 1,03 − 1 ≈ 8,02 % acumulado): el dato no
 * llevaba signo porque era positivo, no porque faltara. El arreglo muestra
 * el signo siempre («+3,00 %» / «-3,00 %») en vez de inventar un negativo.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const { translate, seen } = vi.hoisted(() => ({
    translate: (key: string, params?: Record<string, unknown>) =>
        params ? `${key} ${JSON.stringify(params)}` : key,
    seen: [] as Array<{ value: number | null; options: Record<string, unknown> }>,
}));

vi.mock('@/lib/i18n/client', () => ({
    useT: () => translate,
    useFormat: () => ({
        formatNumber: (v: number | null) => `N(${v})`,
        formatPercent: (v: number | null, opts?: Record<string, unknown>) => {
            const o = opts ?? {};
            seen.push({ value: v, options: o });
            if (typeof v !== 'number') return `P(${v})`;
            const sign = o.signDisplay === 'always' ? (v > 0 ? '+' : v < 0 ? '-' : '') : '';
            return `P(${sign}${Math.abs(v)})`;
        },
        formatDate: (d: string) => `D(${d})`,
    }),
}));

import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import type { PortfolioTearsheet as Tearsheet } from '@/lib/actions/portfolio.actions';

function tearsheetWith(bestDay: number, worstDay: number, n = 2): Tearsheet {
    return {
        metrics: {
            n_observations: n,
            sharpe: null,
            max_drawdown: null,
            win_rate: null,
            cumulative_return: 0.0802,
            best_day: bestDay,
            worst_day: worstDay,
        },
        exposure: null,
        trace: { n_snapshots: n },
    } as unknown as Tearsheet;
}

describe('PortfolioTearsheet: mejor/peor día con signo explícito (A11)', () => {
    it('con los dos retornos en positivo el peor día muestra + (es una ganancia, no un negativo sin signo)', () => {
        seen.length = 0;
        render(<PortfolioTearsheet tearsheet={tearsheetWith(0.0488, 0.03)} />);
        const line = screen.getByText(/portfolio\.tearsheetExtra\.summaryLine/);
        expect(line).toHaveTextContent('"best":"P(+0.0488)"');
        expect(line).toHaveTextContent('"worst":"P(+0.03)"');
        // El mecanismo: signDisplay 'always' en ambas llamadas.
        expect(seen.find((s) => s.value === 0.0488)?.options.signDisplay).toBe('always');
        expect(seen.find((s) => s.value === 0.03)?.options.signDisplay).toBe('always');
    });

    it('con un peor día en negativo el signo es -', () => {
        seen.length = 0;
        render(<PortfolioTearsheet tearsheet={tearsheetWith(0.05, -0.04, 30)} />);
        const line = screen.getByText(/portfolio\.tearsheetExtra\.summaryLine/);
        expect(line).toHaveTextContent('"best":"P(+0.05)"');
        expect(line).toHaveTextContent('"worst":"P(-0.04)"');
    });
});
