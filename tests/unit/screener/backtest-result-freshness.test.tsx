import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { run } = vi.hoisted(() => ({ run: vi.fn() }));
vi.mock('@/lib/actions/screener-backtest.actions', () => ({ runScreenerBacktest: run }));

import ScreenerBacktestPanel from '@/components/screener/ScreenerBacktestPanel';
import type { ScreenerBacktestResult } from '@/lib/actions/screener-backtest.actions';

const initial = {
    estado: 'ok', inicio: '2020-01-01', fin: '2022-01-01', exceso_cagr: 0.03, periodos_ganados: 2, periodos_comparados: 3,
    neto: { retorno_total: 0.1, cagr: 0.05, volatilidad_anual: 0.12, sharpe: null, max_drawdown: -0.09, valor_final: 1.1 },
    supuestos: { benchmark: 'SPY', coste_por_lado_bps: 15 }, curva: [], rebalanceos: [], avisos: [],
};
const runButton = () => screen.getByRole('button', { name: 'Ejecutar backtest' });
const threshold = () => screen.getByRole('textbox', { name: /Umbral/ });
beforeEach(() => vi.resetAllMocks());

describe('resultados del backtest ligados a sus parámetros', () => {
    it('editar una condición retira las cifras del cálculo anterior', async () => {
        run.mockResolvedValueOnce(initial);
        render(<ScreenerBacktestPanel />);
        fireEvent.click(runButton());
        expect(await screen.findByRole('table')).toBeInTheDocument();
        fireEvent.change(threshold(), { target: { value: '0.20' } });
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
    });

    it('un cálculo pendiente o fallido no muestra cifras viejas y permite reintentar', async () => {
        let reject: (reason: unknown) => void = () => { throw new Error('No pending run'); };
        run.mockResolvedValueOnce(initial)
            .mockImplementationOnce(() => new Promise<ScreenerBacktestResult>((_, rejectPromise) => { reject = rejectPromise; }))
            .mockResolvedValueOnce(initial);
        render(<ScreenerBacktestPanel />);
        fireEvent.click(runButton());
        expect(await screen.findByRole('table')).toBeInTheDocument();
        fireEvent.click(runButton());
        expect(threshold()).toBeDisabled();
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        await act(async () => reject(new Error('Offline')));
        expect(screen.getByRole('alert')).toHaveTextContent(/no se pudo ejecutar/i);
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        expect(threshold()).not.toBeDisabled();
        fireEvent.click(runButton());
        expect(await screen.findByRole('table')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
});
