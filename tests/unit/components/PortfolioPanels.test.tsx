import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import PortfolioScores from '@/components/portfolio/PortfolioScores';
import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import { PortfolioValueBreakdown, fxBasisText } from '@/components/portfolio/PortfolioValueBreakdown';

describe('PortfolioScores', () => {
    it('parcial: solo el indicador con dato y los faltantes nombrados una vez, sin cajas «sin datos»', () => {
        render(<PortfolioScores scores={{ quality: null, growth: 55.5, value: null, dividend: null, cagr3y: null }} />);
        expect(screen.queryByText('sin datos')).not.toBeInTheDocument();
        expect(screen.queryByText('—')).not.toBeInTheDocument();
        // La escala se lee en la propia cifra: entero sobre 100, sin
        // decimales de falsa precisión ni «(banda)» sin explicar.
        expect(screen.getByText(/56/)).toBeInTheDocument();
        expect(screen.getByText('/100')).toBeInTheDocument();
        expect(screen.queryByText(/banda/)).not.toBeInTheDocument();
        expect(screen.getByText(/Sin datos para: .*Retorno acumulado/)).toBeInTheDocument();
    });

    it('todos sin dato: un solo estado compacto honesto, no cinco N/D en serie', () => {
        render(<PortfolioScores scores={{ quality: null, growth: null, value: null, dividend: null, cagr3y: null }} />);
        expect(screen.getByTestId('portfolio-scores-empty')).toHaveTextContent(/sesiones verificadas/);
        expect(screen.queryByText('sin datos')).not.toBeInTheDocument();
        expect(screen.queryByText('—')).not.toBeInTheDocument();
    });

    it('error de carga: se dice como error, no como historial sin verificar', () => {
        render(<PortfolioScores scores={{ quality: null, growth: null, value: null, dividend: null, cagr3y: null }} loadError="No se pudieron cargar los indicadores. Reintenta en unos segundos." />);
        expect(screen.getByTestId('portfolio-scores-empty')).toHaveTextContent(/No se pudieron cargar/);
        expect(screen.queryByText(/sesiones verificadas de la cartera/)).not.toBeInTheDocument();
    });

    it('todos con dato: sin aviso de faltantes; 0 real se muestra como 0/100', () => {
        render(<PortfolioScores scores={{ quality: 0, growth: 10, value: 20, dividend: 30, cagr3y: 12.345 }} />);
        expect(screen.queryByText(/Sin datos para/)).not.toBeInTheDocument();
        expect(screen.getByText('0')).toBeInTheDocument();
        expect(screen.getAllByText('/100')).toHaveLength(4);
        expect(document.body.textContent).toMatch(/12,35\s?%|12,34\s?%/);
    });

    it('con varios factores: lectura discriminante más fuerte/débil en una línea', () => {
        render(<PortfolioScores scores={{ quality: 80, growth: 20, value: 50, dividend: null, cagr3y: null }} />);
        const line = screen.getByTestId('portfolio-scores-strongest-weakest');
        expect(line).toHaveTextContent(/Más fuerte: Consistencia \(80\/100\)/);
        expect(line).toHaveTextContent(/Más débil: Retorno \(20\/100\)/);
    });

    it('historial corto: las tres bandas históricas faltan por una sola causa, con el avance real', () => {
        render(<PortfolioScores scores={{ quality: null, growth: null, value: null, dividend: 40, cagr3y: 2.01, historyObservations: 2, historySnapshots: 3 }} />);
        const note = screen.getByTestId('portfolio-scores-history-progress');
        expect(note).toHaveTextContent(/Consistencia, Retorno, Resiliencia/);
        expect(note).toHaveTextContent(/30 sesiones verificadas; hay 3 valoraciones y 2 observaciones/);
        // Sin nombrarlas otra vez como ausencias sueltas.
        expect(screen.queryByText(/Sin datos para/)).not.toBeInTheDocument();
    });
});

describe('PortfolioTearsheet', () => {
    const base = (m: Record<string, unknown> = {}, extra: Record<string, unknown> = {}): any => ({
        metrics: { sharpe: 1.234, max_drawdown: -0.2345, win_rate: 0.55, n_observations: 120, cumulative_return: 0.087, best_day: 0.05, worst_day: -0.06, ...m },
        trace: { method: 'tearsheet_numpy_pandas_v1', n_snapshots: 121, n_returns: 120 },
        exposure: null, ...extra,
    });

    it.each([[null], [{ metrics: null }], [base({ n_observations: 1 })], [base({ n_observations: 0 })]])('datos insuficientes: mensaje, sin cifras (%#)', (ts) => {
        render(<PortfolioTearsheet tearsheet={ts as any} />);
        expect(screen.getByText(/No hay retornos suficientes/)).toBeInTheDocument();
        expect(screen.queryByText('Sharpe')).not.toBeInTheDocument();
    });

    it('con 2 observaciones no hay cajas N/D: resumen, causa y reconstrucción', () => {
        render(<PortfolioTearsheet tearsheet={base({ n_observations: 2 })} />);
        expect(screen.queryByText('Sharpe')).not.toBeInTheDocument();
        expect(screen.queryByText('N/D')).not.toBeInTheDocument();
        expect(screen.getByTestId('tearsheet-insufficient-history')).toBeVisible();
    });

    it('historial corto: progreso hacia las 30 sesiones, sin pasar del mínimo', () => {
        render(<PortfolioTearsheet tearsheet={base({ n_observations: 12 }, { trace: { n_snapshots: 12, n_returns: 12 } })} />);
        const progress = screen.getByTestId('tearsheet-history-progress');
        expect(progress).toHaveTextContent(/12 de 30 sesiones/);
        expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '12');
    });

    it('formatea ratios como porcentaje y Sharpe con 2 decimales', () => {
        render(<PortfolioTearsheet tearsheet={base()} />);
        expect(screen.getByText('1,23')).toBeInTheDocument();
        expect(screen.getByText(/-23,45\s?%/)).toBeInTheDocument();
        expect(screen.getByText(/55,00\s?%/)).toBeInTheDocument();
        expect(document.body.textContent).toMatch(/120 observaciones de rentabilidad · Ret\. acumulado\s+8,70\s?%/);
    });

    it.each([undefined, 29])('120 retornos no bastan sin 30 valoraciones verificadas (%s)', (snapshots) => {
        render(<PortfolioTearsheet tearsheet={base({}, { trace: { n_snapshots: snapshots, n_returns: 120 } })} />);
        expect(screen.queryByText('N/D')).not.toBeInTheDocument();
        expect(screen.getByTestId('tearsheet-insufficient-history')).toBeVisible();
        expect(screen.queryByText('1,23')).not.toBeInTheDocument();
        expect(document.querySelector('svg.text-green-400')).toBeNull();
    });

    it('Sharpe null: N/D y sin color verde por defecto', () => {
        render(<PortfolioTearsheet tearsheet={base({ sharpe: null })} />);
        const value = screen.getByText('Sharpe').previousSibling!.previousSibling as Element;
        expect(value.getAttribute('class')).toContain('text-gray-400');
        expect(screen.getByText('Sharpe').previousElementSibling!.textContent).toBe('N/D');
    });

    it('Sharpe negativo en rojo, positivo en verde', () => {
        const { unmount } = render(<PortfolioTearsheet tearsheet={base({ sharpe: -0.5 })} />);
        expect(document.querySelector('svg.text-red-400')).not.toBeNull();
        unmount();
        render(<PortfolioTearsheet tearsheet={base({ sharpe: 0.5 })} />);
        expect(document.querySelector('svg.text-green-400')).not.toBeNull();
    });

    it('exposicion: posiciones y fecha de corte', () => {
        render(<PortfolioTearsheet tearsheet={base({}, { exposure: { n_positions: 12, snapshot_date: '2026-10-01' } })} />);
        expect(document.body.textContent).toContain('12 posiciones');
        expect(document.body.textContent).toMatch(/datos hasta el 1 oct/);
    });
});

const summary = (over: Record<string, unknown> = {}): any => ({
    equityValue: 10000, totalValue: 8000, cash: -2000, cashAssets: 500, marginDebt: 2500, baseCurrency: 'EUR', status: 'ok', ...over,
});

describe('PortfolioValueBreakdown', () => {
    it('separa caja positiva y deuda de margen (no las netea)', () => {
        render(<PortfolioValueBreakdown summary={summary()} />);
        expect(screen.getByText('Caja (saldos positivos)').nextSibling!.textContent).toMatch(/500/);
        const debt = screen.getByText('Deuda de margen').nextSibling as HTMLElement;
        expect(debt.textContent).toMatch(/2\.?500/);
        expect(debt.className).toContain('text-gray');
        expect(screen.queryByText('Caja / margen neto')).not.toBeInTheDocument();
    });

    it('sin deuda: no se resalta', () => {
        render(<PortfolioValueBreakdown summary={summary({ marginDebt: 0 })} />);
        expect((screen.getByText('Deuda de margen').nextSibling as HTMLElement).className).not.toContain('amber');
    });

    it('sin desglose en el payload: una sola linea neta', () => {
        render(<PortfolioValueBreakdown summary={summary({ cashAssets: undefined, marginDebt: undefined })} />);
        expect(screen.getByText('Caja / margen neto').nextSibling!.textContent).toMatch(/-\s?2\.?000/);
        expect(screen.queryByText('Deuda de margen')).not.toBeInTheDocument();
    });

    it('solo uno de los dos presente tampoco inventa el desglose', () => {
        render(<PortfolioValueBreakdown summary={summary({ marginDebt: undefined })} />);
        expect(screen.getByText('Caja / margen neto')).toBeInTheDocument();
    });

    it('FX incompleto: patrimonio parcial y aviso', () => {
        render(<PortfolioValueBreakdown summary={summary({ status: 'incomplete_fx' })} />);
        expect(screen.getByText('Patrimonio neto (parcial)')).toBeInTheDocument();
        expect(screen.getByText(/Faltan tipos de cambio/)).toBeInTheDocument();
    });

    it('estado ok: sin parcial ni aviso', () => {
        render(<PortfolioValueBreakdown summary={summary()} />);
        expect(screen.getByText('Patrimonio neto')).toBeInTheDocument();
        expect(screen.queryByText(/Faltan tipos de cambio/)).not.toBeInTheDocument();
    });

    it('el patrimonio neto se pinta formateado con su divisa, junto a la etiqueta', () => {
        // Antes: scripts/inicio-hero-money-guard.test.ts (clases del grid y
        // llamada a formatMoney en el fuente; ya estaba en rojo tras mover el
        // hero fuera de PersonalizedOverview). Lo que importa es la cifra
        // visible con divisa; el ancho real lo cubre e2e de móvil.
        render(<PortfolioValueBreakdown summary={summary()} />);
        expect(screen.getByText('Patrimonio neto').nextSibling!.textContent).toMatch(/8\.?000,00\s?€/);
        expect(screen.getByText('Posiciones (bruto)').nextSibling!.textContent).toMatch(/10\.?000,00\s?€/);
    });
});

describe('fxBasisText', () => {
    it('sin tipos: null', () => {
        expect(fxBasisText(summary())).toBeNull();
        expect(fxBasisText(summary({ fxRates: [] }))).toBeNull();
    });

    it('distingue caja de posiciones y da el tipo con 4 decimales', () => {
        const text = fxBasisText(summary({ fxRates: [
            { scope: 'cash', currency: 'USD', rate: 0.8769, as_of: '2026-09-25' },
            { scope: 'positions', currency: 'CAD', rate: 0.6, as_of: '2026-09-26' },
        ] }))!;
        expect(text).toContain('Caja: 1 USD = 0,8769');
        expect(text).toContain('Posiciones: 1 CAD = 0,6000');
        expect(text.split(' · ')).toHaveLength(2);
    });
});
