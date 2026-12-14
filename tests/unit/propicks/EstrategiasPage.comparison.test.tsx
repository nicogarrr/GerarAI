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

async function comparison(verdicts: unknown[]) {
    getStrategyVerdicts.mockResolvedValueOnce({ count: verdicts.length, verdicts });
    render(await Page());
    const table = within(screen.getByTestId('strategy-comparison')).getByRole('table');
    return Array.from(table.querySelectorAll('tbody tr'), (tr) =>
        Array.from(tr.querySelectorAll('td'), (cell) => cell.textContent));
}

describe('Estrategia: comparación del último veredicto', () => {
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
});
