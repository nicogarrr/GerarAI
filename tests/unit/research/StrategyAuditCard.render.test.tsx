import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getFormat: async () => ({
        formatNumber: (v: number) => String(v),
        formatPercent: (v: number) => `${Math.round(v * 100)} %`,
    }),
}));

import { StrategyAuditCard, sortChecks } from '@/components/strategyLab/StrategyAuditCard';
import type { StrategyAudit } from '@/lib/research/strategy-audit';

const base: StrategyAudit = {
    key: 'rot', runKey: 'r1', verdict: 'no_concluyente', state: 'ok', asOf: '2026-12-01', dsr: 0.4, variants: 12, obs: 200,
    metrics: { sharpe: 0.8, annualReturn: 0.07, vol: 0.1, maxDrawdown: -0.2, n: 200, positiveMonths: null, worstMonth: null },
    benchmarkBeaten: null, sharpeDeltaBenchmark: null, annualTurnover: null, segmentStability: null, costBp: null, breakEvenCostBp: null, pbo: null,
    prereg: null, drawdown: null, market: null, delay: null, regimes: null,
    checks: [
        { id: 'a', name: 'Pasa uno', state: 'pasa', value: 1, threshold: 1, reason: 'ok' },
        { id: 'b', name: 'Nd uno', state: 'nd', value: null, threshold: null, reason: 'sin datos' },
        { id: 'c', name: 'Falla uno', state: 'falla', value: 0, threshold: 1, reason: 'mal' },
    ],
    counts: null, warnings: ['aviso x'],
};
const show = async (a: StrategyAudit) => render(await StrategyAuditCard({ audit: a }));

describe('StrategyAuditCard', () => {
    it('ordena fallos, luego N/D, luego pasa', () => {
        expect(sortChecks(base.checks).map((c) => c.state)).toEqual(['falla', 'nd', 'pasa']);
    });
    it('sin pre-registro: exploratoria, fallo en rojo primero, avisos y no es consejo', async () => {
        await show(base);
        expect(screen.getByTestId('audit-exploratory')).toBeInTheDocument();
        const items = screen.getByTestId('audit-checks').querySelectorAll('li');
        expect(items[0]).toHaveAttribute('data-state', 'falla');
        expect(items[0].className).toContain('text-red-400');
        expect(items[1]).toHaveAttribute('data-state', 'nd');
        expect(screen.getByText('aviso x')).toBeInTheDocument();
        expect(screen.getByText(/No es consejo de inversión/)).toBeInTheDocument();
        expect(screen.getByText(/Resultados de la prueba/)).toBeInTheDocument();
        expect(screen.queryByText(/holdout/i)).toBeNull();
    });
    it('cifras ausentes salen N/D, nunca 0', async () => {
        await show({ ...base, dsr: null, variants: null, metrics: { ...base.metrics, sharpe: null, annualReturn: null, maxDrawdown: null }, asOf: null });
        expect(screen.getByText('Rentabilidad por riesgo (Sharpe): N/D. Más alto, mejor.')).toBeInTheDocument();
        expect(screen.getByText('Fiabilidad tras probar muchas variantes (DSR): N/D. Cerca de 1, más creíble.')).toBeInTheDocument();
        expect(screen.getByText('Variantes probadas antes de elegir esta: N/D')).toBeInTheDocument();
        expect(screen.getByText('Rentabilidad anual: N/D')).toBeInTheDocument();
        expect(screen.getByText('Peor caída desde un máximo: N/D')).toBeInTheDocument();
    });
    it('pre-registro con datos nuevos sin huella interna, drawdown, mercado y retraso', async () => {
        await show({
            ...base,
            prereg: { registered: true, sha: 'abcdef1234567890', registeredAt: '2026-11-01', dataUntil: '2026-10-31', newData: true, rulesChanged: false },
            drawdown: { max: -0.25, maxDuration: 40, currentDuration: 3, recovered: false },
            market: { name: 'SPY', sharpe: 0.5, maxDrawdown: -0.3, delta: 0.3, beaten: true },
            delay: { state: 'ok', baseSharpe: 0.8, delaySharpe: 0.6, note: null },
        });
        expect(screen.getByTestId('audit-prereg').textContent).not.toContain('abcdef1234');
        expect(screen.getByTestId('audit-prereg').textContent).toContain('Hay datos nuevos');
        expect(screen.getByText('Peor caída desde un máximo: -25 %')).toBeInTheDocument();
        expect(screen.getByText(/Duración de la mayor caída \(sesiones\): 40/)).toBeInTheDocument();
        expect(screen.getByText('Mercado (SPY): rentabilidad por riesgo 0.5')).toBeInTheDocument();
        expect(screen.getByText(/Con un día de retraso: 0\.6 \(base 0\.8\)/)).toBeInTheDocument();
    });
    it('datos nuevos false y null', async () => {
        const p = { registered: true, sha: null, registeredAt: null, dataUntil: null, newData: false, rulesChanged: null };
        const { unmount } = await show({ ...base, prereg: p });
        expect(screen.getByTestId('audit-prereg').textContent).toContain('Sin datos nuevos');
        unmount();
        await show({ ...base, prereg: { ...p, newData: null } });
        expect(screen.getByTestId('audit-prereg').textContent).toContain('Datos nuevos: N/D');
    });
    it('sin avisos no pinta lista de avisos', async () => {
        await show({ ...base, warnings: [] });
        expect(screen.queryByText('aviso x')).toBeNull();
    });
    it('pre-registro con registered=false sigue siendo exploratoria', async () => {
        await show({ ...base, prereg: { registered: false, sha: 'abc', registeredAt: null, dataUntil: null, newData: null, rulesChanged: null } });
        expect(screen.getByTestId('audit-exploratory')).toBeInTheDocument();
    });
});
