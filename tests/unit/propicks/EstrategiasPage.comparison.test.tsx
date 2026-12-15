import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import Page from '@/app/(root)/propicks/estrategias/page';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import type { StrategyAudit } from '@/lib/research/strategy-audit';

const getStrategyVerdicts = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/strategy-lab.actions', () => ({ getStrategyVerdicts }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getFormat: async () => createFormatters('es'),
}));
vi.mock('@/components/layout/HubChildren', () => ({ HubChildren: () => null }));
vi.mock('@/components/research/FinancialGoalsPanel', () => ({ FinancialGoalsPanel: () => null }));
vi.mock('@/components/strategyLab/StrategyAuditCard', () => ({
    StrategyAuditCard: ({ audit }: { audit: StrategyAudit }) => <article>{audit.runKey}</article>,
}));

const row = (estrategia: string, run_key: string, sharpe: number | null, as_of: string | null = null) => ({
    estrategia, run_key, as_of,
    lote: { metricas: { sharpe } },
});

async function comparison(verdicts: unknown[], canRun?: boolean) {
    getStrategyVerdicts.mockResolvedValueOnce({ count: verdicts.length, verdicts, puede_ejecutar: canRun });
    render(await Page());
    const table = within(screen.getByTestId('strategy-comparison')).getByRole('table');
    return Array.from(table.querySelectorAll('tbody tr'), (tr) =>
        Array.from(tr.querySelectorAll('th, td'), (cell) => cell.textContent));
}

describe('Estrategia: comparación del último veredicto', () => {
    it.each([true, false, undefined])('conserva los veredictos y respeta disponibilidad (%s)', async (canRun) => {
        const rows = await comparison([row('factor', 'r1', 1)], canRun);
        expect(rows[0].slice(0, 2)).toEqual(['factor', '1']);
        expect(screen.queryByTestId('strategy-audit-run') !== null).toBe(canRun === true);
    });

    it('mantiene la primera ejecución de cada estrategia aunque cambien el pre-registro y el corte', async () => {
        // /verdicts ordena por creación descendente; as_of es el corte de datos, no la fecha de ejecución.
        const rows = await comparison([
            { estrategia: 'factor', run_key: 'nuevo', as_of: '2026-03-01', lote: {
                metricas: { sharpe: 1.75, retorno_anual_aritmetico: 0.13 },
                prereg: { estado: 'preregistrada', sha: 'nueva' },
            } },
            row('otra', 'control', 0.7, '2026-03-01'),
            { estrategia: 'factor', run_key: 'antiguo', as_of: '2026-04-01', lote: {
                metricas: { sharpe: 0.3, retorno_anual_aritmetico: 0.02, vol_anual: 0.9 },
                prereg: { estado: 'preregistrada', sha: 'anterior' },
            } },
        ]);
        expect(rows.map((r) => r.slice(0, 2))).toEqual([['factor', '1,75'], ['otra', '0,7']]);
        expect(rows[0][2]).toBe(createFormatters('es').formatPercent(0.13));
        expect(rows[0][3]).toBe('N/D');
        expect(screen.getAllByRole('article').map((card) => card.textContent)).toEqual(['nuevo', 'control', 'antiguo']);
    });

    it('no rescata un Sharpe antiguo si la ejecución actual no tiene métricas', async () => {
        const rows = await comparison([
            row('factor', 'r2', null),
            row('factor_vol10', 'otra', -0.5),
            row('factor', 'r1', 9),
        ]);
        expect(rows.map((r) => r.slice(0, 2))).toEqual([['factor_vol10', '-0,5'], ['factor', 'N/D']]);
    });

    it('desempata por clave como la comparación del motor, sin agrupar estrategias distintas', async () => {
        const rows = await comparison([row('b', 'b1', 0), row('a', 'a1', 0)]);
        expect(rows.map((r) => r.slice(0, 2))).toEqual([['a', '0'], ['b', '0']]);
    });

    it('mantiene cada indicador junto a la estrategia en una región nombrada y accesible por teclado', async () => {
        const strategy = 'hmp09_erc_filtro12m_vol10';
        const rows = await comparison([
            { estrategia: strategy, run_key: 'a', lote: {
                metricas: { sharpe: 1.75, retorno_anual_aritmetico: 0.13, vol_anual: 0.159, dd_max: -0.226, meses_positivos_pct: 0.614 },
                delta_sharpe_vs_benchmark: -0.12, rotacion_anual: 14.25,
            } },
            row('benchmark_spy_vol10', 'b', null),
        ]);
        const name = createTranslator('es')('propicks.audit.comparison');
        const region = screen.getByRole('region', { name });
        expect(region).toHaveAttribute('tabindex', '0');
        const table = within(region).getByRole('table', { name });
        const headers = within(table).getAllByRole('columnheader');
        expect(headers).toHaveLength(8);
        for (const header of headers) expect(header).toHaveAttribute('scope', 'col');
        const names = within(table).getAllByRole('rowheader');
        expect(names.map((cell) => cell.textContent)).toEqual([strategy, 'benchmark_spy_vol10']);
        for (const cell of names) expect(cell).toHaveAttribute('scope', 'row');
        const f = createFormatters('es');
        expect(rows[0]).toEqual([
            strategy, '1,75', f.formatPercent(0.13), f.formatPercent(0.159), f.formatPercent(-0.226),
            f.formatPercent(0.614), '-0,12', '14,25×/año',
        ]);
        expect(rows[1]).toEqual(['benchmark_spy_vol10', ...Array(7).fill('N/D')]);
    });
});
