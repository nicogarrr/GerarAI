import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';

const h = vi.hoisted(() => ({ getSignals: vi.fn() }));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({ fetchHoldingSignals: h.getSignals }));
vi.mock('next/dynamic', () => ({
    default: () => (props: { chartData: unknown[]; currency?: string }) =>
        <div data-testid="donut" data-n={props.chartData.length} data-currency={props.currency ?? ''} />,
}));
import PortfolioDataNotice from '@/components/portfolio/PortfolioDataNotice';
import PortfolioAllocation from '@/components/portfolio/PortfolioAllocation';
import { LocaleProvider } from '@/lib/i18n/client';
import { DcaLevelChip, FairValueLine, useHoldingSignals } from '@/components/portfolio/HoldingSignals';

beforeEach(() => vi.clearAllMocks());

const quality = (over: Record<string, unknown> = {}): any => ({
    status: 'ok', positions: 3, missing_cost_positions: 0, position_dates: ['2026-10-01'], cash_dates: ['2026-10-01'],
    position_sources: [], cash_sources: [], cash_native: { EUR: 100, USD: -50 }, snapshots: 10, complete_snapshots: 8,
    return_observations: 5, latest_snapshot_date: null, latest_pricing_coverage: null, reasons: [], ...over,
});

describe('PortfolioDataNotice', () => {
    it('sin calidad o sin cartera no pinta nada', () => {
        const a = render(<PortfolioDataNotice quality={null} />);
        expect(a.container).toBeEmptyDOMElement();
        const b = render(<PortfolioDataNotice quality={quality({ status: 'no_portfolio' })} />);
        expect(b.container).toBeEmptyDOMElement();
    });

    it('fechas ausentes se declaran, no se dejan en blanco', () => {
        render(<PortfolioDataNotice quality={quality({ position_dates: [], cash_dates: [] })} />);
        const note = screen.getByRole('note');
        expect(note.textContent).toContain('posiciones a fecha no disponible');
        expect(note.textContent).toContain('caja a fecha no disponible');
    });

    it('falta de coste: avisa y dice que no se sustituye por ceros; IBKR explica por que', () => {
        const { unmount } = render(<PortfolioDataNotice quality={quality({ missing_cost_positions: 2 })} />);
        expect(screen.queryByText(/Falta una base de coste válida/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/Falta una base de coste válida en 2 posiciones/)).toBeInTheDocument();
        expect(screen.getByText(/No se sustituyen por ceros ni estimaciones/)).toBeInTheDocument();
        expect(screen.queryByText(/IBKR no entrega/)).not.toBeInTheDocument();
        unmount();
        render(<PortfolioDataNotice quality={quality({ missing_cost_positions: 1, position_sources: ['ibkr_flex'] })} />);
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/IBKR no entrega/)).toBeInTheDocument();
    });

    it('fechas en detalle cerrado; conserva el aviso por captura de pantalla', () => {
        render(<PortfolioDataNotice quality={quality({ reasons: ['mixed_valuation_dates'], position_sources: ['screenshot_confirmed'] })} />);
        expect(screen.queryByText(/no es una foto conciliada del mismo día/)).not.toBeInTheDocument();
        const details = screen.getByText(/Datos de cartera: posiciones a/).closest('details');
        expect(details).not.toBeNull();
        expect(details).not.toHaveAttribute('open');
        expect(screen.queryByText(/posiciones importadas desde una captura/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/posiciones importadas desde una captura/)).toBeInTheDocument();
    });

    it('sin incidencias no hay avisos ambar; saldo negativo se conserva como deuda', () => {
        render(<PortfolioDataNotice quality={quality()} />);
        expect(screen.queryByText(/Falta una base de coste/)).not.toBeInTheDocument();
        expect(screen.queryByText(/foto conciliada/)).not.toBeInTheDocument();
        const note = screen.getByRole('note').textContent!;
        expect(note).toMatch(/-\$?50/);
        expect(note).toContain('deuda de margen');
        expect(note).toContain('10 valoraciones guardadas, 8 con cobertura');
    });
});

const holding = (symbol: string, value: number, extra: Record<string, unknown> = {}): any => ({
    symbol, value, cost: value, gain: 0, gainPercent: 0, valueMissing: false, fxMissing: false, ...extra,
});

describe('PortfolioAllocation', () => {
    it('vacia: invita a anadir posiciones', () => {
        render(<PortfolioAllocation holdings={[]} />);
        expect(screen.getByText('Añade posiciones para ver la distribución')).toBeInTheDocument();
    });

    it('pesos suman 100 entre las valoradas; sin valor o valoración suspendida queda fuera y se avisa', async () => {
        render(<PortfolioAllocation holdings={[holding('AAA', 300), holding('BBB', 100), holding('CCC', 0, { valueMissing: true }), holding('DDD', 50, { valuationHold: { reason: 'suspensión', effectiveDate: '2026-10-01' } })]} baseCurrency="EUR" />);
        const legend = document.getElementById('portfolio-allocation-legend')!;
        expect(legend.textContent).toMatch(/AAA.*75,0\s?%/);
        expect(legend.textContent).toMatch(/BBB.*25,0\s?%/);
        expect(legend.textContent).not.toContain('CCC');
        expect(legend.textContent).not.toContain('DDD');
        expect(screen.getByText(/Reparto incompleto: 2 posiciones sin valor/)).toBeInTheDocument();
        // Barras compactas, sin donut grande ni contador protagonista.
        expect(screen.queryByTestId('donut')).not.toBeInTheDocument();
    });

    it('coste pendiente de conciliación (fxMissing) NO excluye del reparto: pesos sobre valor de mercado', () => {
        // Estado real de prod 2026-10-29: base de coste IBKR pendiente en toda
        // la cartera; el donut decía «ninguna posición tiene valor disponible»
        // con el valor bruto a la vista.
        render(<PortfolioAllocation holdings={[holding('AAA', 300, { cost: 0, fxMissing: true }), holding('BBB', 100, { cost: 0, fxMissing: true })]} />);
        const legend = document.getElementById('portfolio-allocation-legend')!;
        expect(legend.textContent).toMatch(/AAA.*75,0\s?%/);
        expect(legend.textContent).toMatch(/BBB.*25,0\s?%/);
        expect(screen.queryByText(/Distribución N\/D/)).not.toBeInTheDocument();
        expect(screen.queryByText(/sin valor/)).not.toBeInTheDocument();
        expect(screen.getByText('Peso entre posiciones valoradas, sin caja')).toBeInTheDocument();
    });

    it('una sola sin valor: singular', () => {
        render(<PortfolioAllocation holdings={[holding('AAA', 10), holding('CCC', 0, { valueMissing: true })]} />);
        expect(screen.getByText(/1 posición sin valor/)).toBeInTheDocument();
    });

    it.each([
        ['es', /100,0\s?%/, 'Peso entre posiciones valoradas, sin caja', /Reparto incompleto: 1 posición sin valor/, /AAA tiene un peso del 100,0\s?% entre las posiciones valoradas, sin contar la caja/, /de tu cartera/],
        ['en', /100\.0\s?%/, 'Weight across valued positions, excluding cash', /Incomplete allocation: 1 position without value/, /AAA accounts for 100\.0\s?% of the valued positions, excluding cash/, /of your portfolio/],
    ] as const)('el 100 %% del reparto no implica el 100 %% de la cartera (%s)', (locale, pct, basis, warning, summary, wholePortfolio) => {
        const view = (quantity: number) => <LocaleProvider locale={locale}><PortfolioAllocation cash={5} holdings={[
            holding('AAA', 10, { quantity: 1 }), holding('CCC', 0, { quantity, valueMissing: true }),
        ]} /></LocaleProvider>;
        const { rerender } = render(view(1));
        expect(document.getElementById('portfolio-allocation-legend')?.textContent).toMatch(pct);
        expect(screen.getByText(basis)).toBeVisible();
        expect(screen.getByText(warning)).toBeVisible();
        expect(screen.queryByText(summary)).not.toBeInTheDocument();
        expect(screen.queryByText(wholePortfolio)).not.toBeInTheDocument();
        // Una posición cerrada obsoleta no cuenta como falta de cobertura.
        rerender(view(0));
        expect(screen.getByText(summary)).toBeVisible();
        expect(screen.queryByText(wholePortfolio)).not.toBeInTheDocument();
        expect(screen.queryByText(warning)).not.toBeInTheDocument();
    });

    it('ninguna valorada: hueco discreto, sin donut ni contador falso', () => {
        render(<PortfolioAllocation holdings={[holding('CCC', 0, { valueMissing: true })]} />);
        expect(screen.getByText(/ninguna posición tiene valor disponible/)).toBeInTheDocument();
        expect(screen.queryByTestId('donut')).not.toBeInTheDocument();
    });

    it('caja negativa se muestra como margen en rojo y fuera del reparto', async () => {
        render(<PortfolioAllocation holdings={[holding('AAA', 100)]} cash={-2500} baseCurrency="EUR" />);
        const label = screen.getByText('Caja (margen)');
        expect(label).toBeInTheDocument();
        const row = label.parentElement!;
        expect(row.textContent).toMatch(/-\s?2\.?500/);
        expect(row.querySelector('.text-red-400')).not.toBeNull();
        expect(document.getElementById('portfolio-allocation-legend')?.textContent).toMatch(/AAA.*100,0\s?%/);
    });

    it('un corto entra en el reparto con peso negativo y el wipeout no lleva doble negativo', () => {
        // Largo 150 (15 acc.) + corto −50 (−5 acc.) + deuda 50:
        // equity firmado 100, neto 50, bruto 200 (400 % del neto).
        render(<PortfolioAllocation
            holdings={[holding('LNG', 150, { quantity: 15 }), holding('SHT', -50, { quantity: -5 })]}
            cash={-50} baseCurrency="EUR" netValue={50} equityValue={100}
            grossExposureValue={200} marginDebt={50}
        />);
        const legend = document.getElementById('portfolio-allocation-legend')!;
        expect(legend.textContent).toMatch(/LNG.*75,0\s?%/);
        expect(legend.textContent).toMatch(/SHT.*[-−]25,0\s?%/);
        // Peso sobre el neto firmado: 150/50 y −50/50.
        expect(screen.getByTestId('allocation-net-weight-LNG')).toHaveTextContent(/300,0\s?%/);
        expect(screen.getByTestId('allocation-net-weight-SHT')).toHaveTextContent(/[-−]100,0\s?%/);
        const risk = screen.getByTestId('allocation-net-risk');
        expect(risk).toHaveTextContent(/Exposición bruta: 400\s?%/);
        // La copy ya dice «caen»/«caída del»: la magnitud va sin signo.
        expect(risk).toHaveTextContent(/caen 20\s?%/);
        expect(risk).not.toHaveTextContent(/caen -20/);
        expect(risk).toHaveTextContent(/caída uniforme del 50\s?%/);
        expect(risk).not.toHaveTextContent(/del -50/);
    });

    it('si falta FX no calcula el peso neto ni el shock con un subtotal apalancado', () => {
        // Puede faltar FX solo de caja: todas las acciones tienen precio.
        render(<PortfolioAllocation holdings={[holding('TSTEU', 1000)]} cash={-400}
            netValue={600} equityValue={1000} marginDebt={400} grossExposureValue={1000}
            baseCurrency="EUR" valuationComplete={false} />);
        expect(screen.getByText('Peso entre posiciones valoradas, sin caja')).toBeInTheDocument();
        expect(screen.getByText('No se muestra el riesgo sobre el patrimonio neto porque la valoración está incompleta.')).toBeInTheDocument();
        expect(screen.queryByTestId('allocation-net-weight-TSTEU')).not.toBeInTheDocument();
        expect(screen.queryByTestId('allocation-net-risk')).not.toBeInTheDocument();
    });

    it.each([
        ['es', /^El umbral teórico de caída uniforme que anularía tu patrimonio neto es inferior al 0,01\s?%\.$/, /^Distancia a la llamada de margen.*N\/D/],
        ['en', /^The theoretical threshold for a uniform fall that would wipe out your net worth is below 0\.01%\.$/, /^Distance to a margin call.*N\/A/],
    ] as const)('umbral positivo diminuto no se pinta como cero en Cartera (%s)', (locale, sentence, margin) => {
        render(<LocaleProvider locale={locale}><PortfolioAllocation holdings={[holding('AAA', 100_000, { quantity: 1 })]}
            cash={-99_999} netValue={1} equityValue={100_000} grossExposureValue={100_000} marginDebt={99_999} /></LocaleProvider>);
        const card = within(screen.getByTestId('allocation-net-risk'));
        expect(card.getByText(sentence)).toBeVisible();
        expect(card.getByText(margin)).toBeVisible();
    });

    it('sin patrimonio positivo no presenta un umbral de anulación', () => {
        render(<PortfolioAllocation holdings={[holding('AAA', 100_000, { quantity: 1 })]}
            cash={-100_000} netValue={0} equityValue={100_000} grossExposureValue={100_000} marginDebt={100_000} />);
        expect(screen.queryByText(/anularía tu patrimonio/)).not.toBeInTheDocument();
    });

    it('caja positiva y caja 0', () => {
        const { unmount } = render(<PortfolioAllocation holdings={[holding('AAA', 100)]} cash={500} />);
        expect(screen.getByText('Caja')).toBeInTheDocument();
        unmount();
        render(<PortfolioAllocation holdings={[holding('AAA', 100)]} cash={0} />);
        expect(screen.queryByText('Caja')).not.toBeInTheDocument();
    });

    it('solo caja (sin posiciones) no cae en el estado vacio', () => {
        render(<PortfolioAllocation holdings={[]} cash={100} />);
        expect(screen.queryByText('Añade posiciones para ver la distribución')).not.toBeInTheDocument();
        expect(screen.getByText(/ninguna posición tiene valor disponible/)).toBeInTheDocument();
    });
});

describe('useHoldingSignals', () => {
    it('sin simbolos devuelve vacio sin llamar al backend', () => {
        const { result } = renderHook(() => useHoldingSignals([]));
        expect(result.current).toEqual({ fairValues: {}, dca: null });
        expect(h.getSignals).not.toHaveBeenCalled();
    });

    it('una sola peticion con simbolos unicos, mayusculas y ordenados', async () => {
        const value = { fairValues: {}, dca: {} };
        h.getSignals.mockResolvedValue(value);
        const { result } = renderHook(() => useHoldingSignals(['msft', 'AAPL', 'aapl']));
        expect(result.current).toBeNull();
        await waitFor(() => expect(result.current).toEqual(value));
        expect(h.getSignals).toHaveBeenCalledTimes(1);
        expect(h.getSignals).toHaveBeenCalledWith(['AAPL', 'MSFT']);
    });

    it('si falla degrada a vacio, nunca lanza', async () => {
        h.getSignals.mockRejectedValue(new Error('x'));
        const { result } = renderHook(() => useHoldingSignals(['AAPL']));
        await waitFor(() => expect(result.current).toEqual({ fairValues: {}, dca: null }));
    });

    it('si cambian las posiciones no se pinta la lectura vieja', async () => {
        h.getSignals.mockResolvedValueOnce({ fairValues: {}, dca: {} });
        const { result, rerender } = renderHook(({ s }) => useHoldingSignals(s), { initialProps: { s: ['AAA'] } });
        await waitFor(() => expect(result.current).not.toBeNull());
        h.getSignals.mockReturnValueOnce(new Promise(() => {}));
        rerender({ s: ['BBB'] });
        expect(result.current).toBeNull();
    });
});

describe('DcaLevelChip y FairValueLine', () => {
    it('cargando: puntos suspensivos', () => {
        const a = render(<DcaLevelChip symbol="A" signals={null} />);
        expect(a.container.textContent).toBe('…');
        const b = render(<FairValueLine symbol="A" price={1} priceCurrency="USD" signals={null} />);
        expect(b.container.textContent).toBe('…');
    });

    it('DCA sin evaluar no afirma que el motor esté inactivo', () => {
        render(<DcaLevelChip symbol="A" signals={{ fairValues: {}, dca: null }} />);
        expect(screen.getByText('Sin nivel')).toHaveAttribute('title', 'Este ticker aún no tiene nivel DCA evaluado.');
        expect(screen.queryByText('Señales no disponibles')).not.toBeInTheDocument();
    });

    it('ticker sin nivel evaluado', () => {
        render(<DcaLevelChip symbol="A" signals={{ fairValues: {}, dca: {} }} />);
        expect(screen.getByText('Sin nivel')).toHaveAttribute('title', 'Este ticker aún no tiene nivel DCA evaluado.');
    });

    it('nivel provisional con color y mes en formacion', () => {
        render(<DcaLevelChip symbol="a" signals={{ fairValues: {}, dca: { A: { level: 2, label: '2X DCA', forming: true, signalDate: '2026-09-30', color: 'rgb(1, 2, 3)', fg: 'rgb(4, 5, 6)' } } }} />);
        const chip = screen.getByText('2X DCA (provisional)');
        expect(chip).toHaveStyle({ backgroundColor: 'rgb(1, 2, 3)', color: 'rgb(4, 5, 6)' });
        expect(chip.getAttribute('title')).toContain('cierre');
    });

    it('sin valor justo: guion visible y motivo en etiqueta accesible y título', () => {
        render(<FairValueLine symbol="A" price={10} priceCurrency="USD" signals={{ fairValues: {}, dca: null }} />);
        const missing = screen.getByLabelText('Sin tesis publicada ni valoración del motor');
        expect(missing).toHaveTextContent(/^—$/);
        expect(missing).toHaveAttribute('title', 'Sin tesis publicada ni valoración del motor');
        expect(screen.queryByText('Señales no disponibles')).not.toBeInTheDocument();
    });

    it('una lectura fallida se distingue de una lectura sin señales', () => {
        const absent = { fairValues: {}, dca: null };
        render(<>
            <DcaLevelChip symbol="A" signals={absent} failed />
            <FairValueLine symbol="A" price={10} priceCurrency="USD" signals={absent} failed />
        </>);
        const failures = screen.getAllByText('Señales no disponibles');
        expect(failures).toHaveLength(2);
        for (const status of failures) expect(status).toHaveAttribute('title', expect.stringContaining('Recarga la página para reintentarlo.'));
        expect(screen.queryByText('Sin nivel')).not.toBeInTheDocument();
        expect(screen.queryByLabelText('Sin tesis publicada ni valoración del motor')).not.toBeInTheDocument();
    });

    const fair = (over = {}): any => ({ value: 120, source: 'tesis', label: 'Tesis v3', asOf: '2026-10-01', currency: 'USD', publishable: true, ...over });

    it('margen frente al precio solo si la divisa coincide', () => {
        const { unmount } = render(<FairValueLine symbol="a" price={100} priceCurrency="usd" signals={{ fairValues: { A: fair() }, dca: null }} />);
        expect(screen.getByText(/\+20,0\s?%/).className).toContain('text-good');
        unmount();
        render(<FairValueLine symbol="A" price={100} priceCurrency="EUR" signals={{ fairValues: { A: fair() }, dca: null }} />);
        expect(screen.queryByText(/%/)).not.toBeInTheDocument();
        expect(screen.getByText('Tesis v3')).toBeInTheDocument();
    });

    it('precio por encima del valor justo: margen negativo', () => {
        render(<FairValueLine symbol="A" price={150} priceCurrency="USD" signals={{ fairValues: { A: fair() }, dca: null }} />);
        expect(screen.getByText(/-20,0\s?%/).className).toContain('text-bad');
    });

    it('divisa del valor justo invalida: numero sin simbolo inventado', () => {
        const { container } = render(<FairValueLine symbol="A" price={100} priceCurrency="USD" signals={{ fairValues: { A: fair({ currency: 'XXXXX' }) }, dca: null }} />);
        expect(container.textContent).toContain('120');
        expect(container.textContent).not.toContain('$');
    });
});
