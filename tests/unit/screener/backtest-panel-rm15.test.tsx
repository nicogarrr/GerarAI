import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { run } = vi.hoisted(() => ({ run: vi.fn() }));
vi.mock('@/lib/actions/screener-backtest.actions', () => ({ runScreenerBacktest: run }));

import { LocaleProvider } from '@/lib/i18n/client';
import ScreenerBacktestPanel from '@/components/screener/ScreenerBacktestPanel';
import type { ScreenerBacktestResult } from '@/lib/actions/screener-backtest.actions';

const base: ScreenerBacktestResult = {
    estado: 'ok', inicio: '2020-01-01', fin: '2022-01-01', exceso_cagr: 0.03,
    periodos_ganados: 2, periodos_comparados: 3,
    neto: { retorno_total: 0.1, cagr: 0.05, volatilidad_anual: 0.12, sharpe: 1.234, max_drawdown: -0.09, valor_final: 1.1 },
    bruto: null,
    benchmark: { retorno_total: 0.07, cagr: 0.02, volatilidad_anual: 0.1, sharpe: null, max_drawdown: -0.05, valor_final: 1.07 },
    supuestos: { benchmark: 'SPY', coste_por_lado_bps: 15 },
    curva: [], rebalanceos: [], avisos: [],
} as unknown as ScreenerBacktestResult;

const renderPanel = (locale: 'es' | 'en' = 'es') =>
    render(<LocaleProvider locale={locale}><ScreenerBacktestPanel /></LocaleProvider>);

beforeEach(() => { vi.resetAllMocks(); });

describe('RM-15: signos por tipo de métrica y números con locale', () => {
    it.each([
        ['es', ['+5,0 %', '+10,0 %', '12,0 %', '-9,0 %', '1,23'], '+12,0 %'],
        ['en', ['+5.0%', '+10.0%', '12.0%', '-9.0%', '1.23'], '+12.0%'],
    ] as const)('rentabilidad con signo, volatilidad/drawdown sin «+» forzado (%s)', async (locale, texts, volConMas) => {
        run.mockResolvedValueOnce(base);
        renderPanel(locale);
        fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? 'Ejecutar backtest' : 'Run backtest' }));
        for (const text of texts) expect(await screen.findByText(text)).toBeInTheDocument();
        // La volatilidad nunca lleva «+» forzado.
        expect(screen.queryByText(volConMas)).not.toBeInTheDocument();
    });

    it.each([
        ['es', 'Ejecutar backtest', 'Del 1 ene 2020 al 1 ene 2022'],
        ['en', 'Run backtest', 'From Jan 1, 2020 to Jan 1, 2022'],
    ] as const)('no deja fechas ISO en el resumen de resultados (%s)', async (locale, button, period) => {
        run.mockResolvedValueOnce(base);
        renderPanel(locale);
        fireEvent.click(screen.getByRole('button', { name: button }));
        await screen.findByRole('table');
        expect(screen.getByText((text) => text.startsWith(period))).toBeVisible();
        expect(screen.queryByText(/2020-01-01|2022-01-01/)).not.toBeInTheDocument();
    });

    it('datos nulos se leen como ausencia, no como cifra inventada', async () => {
        run.mockResolvedValueOnce({
            ...base,
            neto: { retorno_total: null, cagr: null, volatilidad_anual: null, sharpe: null, max_drawdown: null, valor_final: null },
            benchmark: null,
        } as unknown as ScreenerBacktestResult);
        renderPanel();
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect((await screen.findAllByText('—')).length).toBeGreaterThanOrEqual(5);
    });
});

describe('RM-15: entradas sin validar', () => {
    it.each([
        ['es', '1500,01', /Coste por lado/, 'Ejecutar backtest'],
        ['en', '1500.01', /Cost per side/, 'Run backtest'],
    ] as const)('no envía un deslizamiento fuera del límite de la API (%s)', async (locale, cost, label, button) => {
        run.mockResolvedValueOnce(base);
        renderPanel(locale);
        const input = screen.getByRole('textbox', { name: label });
        fireEvent.change(input, { target: { value: cost } });
        fireEvent.click(screen.getByRole('button', { name: button }));
        expect(run).not.toHaveBeenCalled();
        expect(input).toHaveFocus();
        expect(input).toHaveAttribute('aria-invalid', 'true');

        fireEvent.change(input, { target: { value: '1500' } });
        fireEvent.click(screen.getByRole('button', { name: button }));
        expect(run).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ commissionBps: 500, slippageBps: 1000 }));
        expect(await screen.findByRole('table')).toBeVisible();
    });

    it('topN o años inválidos no lanzan el cálculo y lo explican', async () => {
        renderPanel();
        fireEvent.change(screen.getByRole('textbox', { name: /Empresas en cartera|Holdings/ }), { target: { value: 'abc' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('Los datos introducidos no son válidos.');
        expect(screen.getByRole('textbox', { name: /Empresas en cartera|Holdings/ })).toHaveFocus();
        expect(run).not.toHaveBeenCalled();

        fireEvent.change(screen.getByRole('textbox', { name: /Empresas en cartera|Holdings/ }), { target: { value: '10' } });
        fireEvent.change(screen.getByRole('textbox', { name: /Años de historia|Years of history/ }), { target: { value: '99' } });
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('Los datos introducidos no son válidos.');
        expect(screen.getByRole('textbox', { name: /Años de historia|Years of history/ })).toHaveFocus();
        expect(run).not.toHaveBeenCalled();

        fireEvent.change(screen.getByRole('textbox', { name: /Años de historia|Years of history/ }), { target: { value: '10' } });
        run.mockResolvedValueOnce(base);
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect(await screen.findByRole('table')).toBeInTheDocument();
        expect(run).toHaveBeenCalledWith(expect.objectContaining({ topN: 10, years: 10 }));
    });
});

describe('RM-15: el gráfico declara sus series y no une huecos', () => {
    const withGap = {
        ...base,
        curva: [
            { fecha: '2020-01-01', neto: 1, bruto: 1, benchmark: 1 },
            { fecha: '2020-02-01', neto: 1.1, bruto: 1.1, benchmark: 1.02 },
            { fecha: '2020-03-01', neto: 1.2, bruto: 1.2, benchmark: null },
            { fecha: '2020-04-01', neto: 1.3, bruto: 1.3, benchmark: 1.05 },
            { fecha: '2020-05-01', neto: 1.4, bruto: 1.4, benchmark: 1.06 },
        ],
        rebalanceos: [
            { decision: '2021-12-30', ejecucion: '2022-01-03', seleccionadas: [{ ticker: 'AAA' }], max_conocido_desde: '2021-12-15' },
        ],
    } as unknown as ScreenerBacktestResult;

    it('el hueco del benchmark son dos tramos y el nombre cubre ambas series (es/en)', async () => {
        for (const [locale, aria, net] of [
            ['es', 'Curva neta de la estrategia frente a SPY; los tramos sin dato quedan en blanco.', 'Neto'],
            ['en', 'Net strategy curve against SPY; stretches without data are left blank.', 'Net'],
        ] as const) {
            run.mockResolvedValueOnce(withGap);
            const { unmount } = renderPanel(locale);
            fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? 'Ejecutar backtest' : 'Run backtest' }));
            const chart = await screen.findByRole('img', { name: aria });
            // 1 tramo neto continuo + 2 tramos de benchmark separados por el hueco.
            expect(chart.querySelectorAll('polyline')).toHaveLength(3);
            const figure = chart.closest('figure') as HTMLElement;
            expect(figure).toHaveTextContent(net);
            expect(figure).toHaveTextContent('SPY');
            unmount();
        }
    });

    it('las fechas de decisión, ejecución y disponibilidad salen formateadas', async () => {
        run.mockResolvedValueOnce(withGap);
        renderPanel();
        fireEvent.click(screen.getByRole('button', { name: 'Ejecutar backtest' }));
        expect(await screen.findByText(/30 dic 2021 → 3 ene 2022/)).toBeInTheDocument();
        expect(screen.getByText(/publicado el 15 dic 2021/)).toBeInTheDocument();
        expect(screen.queryByText(/2021-12-30/)).not.toBeInTheDocument();
    });
});
