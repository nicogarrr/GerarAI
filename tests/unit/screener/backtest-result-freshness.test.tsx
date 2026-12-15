import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { run } = vi.hoisted(() => ({ run: vi.fn() }));
vi.mock('@/lib/actions/screener-backtest.actions', () => ({ runScreenerBacktest: run }));

import { LocaleProvider } from '@/lib/i18n/client';
import ScreenerBacktestPanel from '@/components/screener/ScreenerBacktestPanel';
import type { ScreenerBacktestResult } from '@/lib/actions/screener-backtest.actions';

const initial = {
    estado: 'ok', inicio: '2020-01-01', fin: '2022-01-01', exceso_cagr: 0.03, periodos_ganados: 2, periodos_comparados: 3,
    neto: { retorno_total: 0.1, cagr: 0.05, volatilidad_anual: 0.12, sharpe: null, max_drawdown: -0.09, valor_final: 1.1 },
    supuestos: { benchmark: 'SPY', coste_por_lado_bps: 15 }, curva: [], rebalanceos: [], avisos: [],
};
const runButton = () => screen.getByRole('button', { name: 'Ejecutar backtest' });
const threshold = () => screen.getByRole('textbox', { name: /Umbral/ });
beforeEach(() => { vi.resetAllMocks(); });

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


describe('números decimales del backtest', () => {
    it.each([
        ['es', '0,10', '12,5', 'Ejecutar backtest', /Umbral/, /Coste por lado/],
        ['en', '0.10', '12.5', 'Run backtest', /Threshold/, /Cost per side/],
    ] as const)('envía lo escrito en %s sin cambiar el umbral ni convertir el coste en cero', async (locale, thresholdText, costText, runLabel, thresholdLabel, costLabel) => {
        run.mockResolvedValueOnce(initial);
        render(<LocaleProvider locale={locale}><ScreenerBacktestPanel /></LocaleProvider>);
        fireEvent.change(screen.getByRole('textbox', { name: thresholdLabel }), { target: { value: thresholdText } });
        fireEvent.change(screen.getByRole('textbox', { name: costLabel }), { target: { value: costText } });
        fireEvent.click(screen.getByRole('button', { name: runLabel }));
        expect(await screen.findByRole('table')).toBeInTheDocument();
        const [request] = run.mock.calls[0];
        expect(request.threshold).toBe(0.1);
        expect(request.commissionBps + request.slippageBps).toBeCloseTo(12.5);
    });

    it.each([
        ['', '15', 'Umbral'], ['0,10', '', 'Coste por lado'], ['0,10', '-1', 'Coste por lado'],
        ['0,10', '1.234', 'Coste por lado'],
    ])('no ejecuta entradas vacías o ambiguas: umbral %s, coste %s', (thresholdText, costText, invalid) => {
        run.mockResolvedValueOnce(initial);
        render(<ScreenerBacktestPanel />);
        fireEvent.change(threshold(), { target: { value: thresholdText } });
        fireEvent.change(screen.getByRole('textbox', { name: /Coste por lado/ }), { target: { value: costText } });
        fireEvent.click(runButton());
        const field = screen.getByRole('textbox', { name: new RegExp(invalid) });
        expect(run).not.toHaveBeenCalled();
        expect(field).toHaveFocus();
        expect(field).toHaveAttribute('aria-describedby', screen.getByRole('alert').id);
    });

    it('respeta un cero expresamente introducido', async () => {
        run.mockResolvedValueOnce(initial);
        render(<ScreenerBacktestPanel />);
        fireEvent.change(threshold(), { target: { value: '0' } });
        fireEvent.change(screen.getByRole('textbox', { name: /Coste por lado/ }), { target: { value: '0' } });
        fireEvent.click(runButton());
        expect(await screen.findByRole('table')).toBeInTheDocument();
        expect(run).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ threshold: 0, commissionBps: 0, slippageBps: 0 }));
    });
});
