import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import PortfolioSummary from '@/components/portfolio/PortfolioSummary';
import type { PortfolioHolding, PortfolioSummary as Summary } from '@/lib/actions/portfolio.actions';
import { formatMoney, formatPercent } from '@/lib/format';

function holding(overrides: Partial<PortfolioHolding> = {}): PortfolioHolding {
    return {
        symbol: 'AAPL',
        quantity: 10,
        avgPrice: 100,
        currentPrice: 120,
        valuationHold: null,
        value: 1200,
        cost: 1000,
        gain: 200,
        gainPercent: 20,
        nativeCurrency: 'USD',
        baseCurrency: 'EUR',
        fxMissing: false,
        nativeGain: 200,
        nativeCost: 1000,
        valueMissing: false,
        firstBuyDate: '2025-01-02',
        holdingDays: 300,
        fiscalBucket: 'corto_plazo',
        ...overrides,
    };
}

function summary(overrides: Partial<Summary> = {}): Summary {
    return {
        totalValue: 1700,
        totalCost: 1000,
        totalGain: 200,
        totalGainPercent: 20,
        holdings: [holding()],
        equityValue: 1200,
        cash: 500,
        baseCurrency: 'EUR',
        status: 'ok',
        missingFx: [],
        valuationHold: [],
        ...overrides,
    };
}

// Intl usa espacios duros (U+00A0/U+202F); toHaveTextContent normaliza el
// texto recibido a espacios simples, así que el esperado se normaliza igual.
const norm = (s: string) => s.replace(/\s+/g, ' ');
const money = (v: number) => norm(formatMoney(v, 'EUR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

/** Valor de la tarjeta cuyo rótulo es `label` (el <p> siguiente al rótulo). */
function cardValue(label: string): HTMLElement {
    const value = screen.getByText(label).nextElementSibling;
    if (!(value instanceof HTMLElement)) throw new Error(`sin valor para ${label}`);
    return value;
}

describe('PortfolioSummary', () => {
    it('coste IBKR en revisión oculta los totales de coste y ganancia, no el valor', () => {
        render(<PortfolioSummary summary={summary({ holdings: [holding({ costReviewMessage: 'Revisión IBKR', fxMissing: true })] })} />);
        // Sin muro amarillo ni N/D en primer plano: hueco discreto y el
        // detalle tras la (i) del coste.
        expect(screen.queryByText(/diferencias entre el extracto/)).not.toBeInTheDocument();
        expect(document.body.textContent).not.toContain('N/D');
        expect(cardValue('Coste de las posiciones')).toHaveTextContent(/^—$/);
        expect(cardValue('Ganancia/Pérdida')).toHaveTextContent(/^—$/);
        expect(cardValue('Valor total (neto)')).toHaveTextContent(money(1700));
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.getByText(/diferencias entre el extracto/)).toBeInTheDocument();
    });
    it('hueco con motivo: el mensaje real de revisión vive una vez tras la (i) y enlaza a Ajustes', () => {
        render(<PortfolioSummary summary={summary({ holdings: [holding({ costReviewMessage: 'Revisión IBKR', fxMissing: true })] })} />);
        expect(screen.queryByText(/Revisión IBKR/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.getAllByText(/Revisión IBKR/)).toHaveLength(1);
        const links = screen.getAllByRole('link', { name: 'Revisar en Ajustes →' });
        expect(links).toHaveLength(1);
        expect(links[0]).toHaveAttribute('href', '/settings');
    });
    it('mixta (A21): una posición en revisión no convierte en N/D la G/P de las valoradas, igual que Inicio', () => {
        render(<PortfolioSummary summary={summary({
            totalsExcluded: 1,
            holdings: [
                holding(),
                holding({ symbol: 'REVISAR', cost: 0, gain: 0, gainPercent: 0, fxMissing: true, costReviewMessage: 'Revisión IBKR' }),
            ],
        })} />);
        expect(cardValue('Coste de las posiciones')).toHaveTextContent(money(1000));
        expect(cardValue('Ganancia/Pérdida')).toHaveTextContent(money(200));
        expect(screen.getByText(/no incluye las demás/)).toBeInTheDocument();
        expect(screen.getByText(/No incluye 1 posición/)).toBeInTheDocument();
    });
    it('sin base de coste y sin revisión: motivo genérico con enlace, sin inventar la causa', () => {
        render(
            <PortfolioSummary
                summary={summary({ totalCost: 0, totalGain: 0, totalGainPercent: 0, holdings: [holding({ cost: 0, gain: 0, gainPercent: 0 })] })}
            />,
        );
        expect(screen.queryByText(/Sin base de coste válida/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.getAllByText(/Sin base de coste válida/)).toHaveLength(1);
    });
    it('no pide corregir el coste cuando hay coste y solo falta la cotización', () => {
        render(<PortfolioSummary hideTotals summary={summary({
            totalGain: null, totalGainPercent: null,
            holdings: [holding({ cost: 1000, quoteMissing: true, gain: null, gainPercent: null })],
        })} />);
        expect(screen.getByTestId('portfolio-cost-nodata-reason')).toHaveTextContent('Sin cotización actual');
        expect(screen.getByTestId('portfolio-cost-nodata-reason').querySelector('a')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.queryByText(/Sin base de coste válida/)).toBeNull();
    });
    it('con datos no hay motivo ni enlace a Ajustes', () => {
        render(<PortfolioSummary summary={summary()} />);
        expect(screen.queryByText(/Revisar en Ajustes/)).toBeNull();
    });
    it('pinta valor neto, coste, G/P y ganancia sobre coste en la divisa base con formato es-ES', () => {
        render(<PortfolioSummary summary={summary()} />);
        expect(cardValue('Valor total (neto)')).toHaveTextContent(money(1700));
        expect(screen.getByText(/Posiciones/)).toHaveTextContent(`Posiciones ${money(1200)} + efectivo ${money(500)} = patrimonio ${money(1700)}`);
        expect(cardValue('Coste de las posiciones')).toHaveTextContent(money(1000));
        expect(cardValue('Ganancia/Pérdida')).toHaveTextContent(money(200));
        const ganancia = screen.getByText('Ganancia sobre coste').nextElementSibling as HTMLElement;
        expect(ganancia).toHaveTextContent(norm(formatPercent(20, { fromRatio: false, digits: 2, signDisplay: 'always' })));
        // es-ES: coma decimal y símbolo de euro, nunca "1,700.00".
        expect(cardValue('Valor total (neto)').textContent).toMatch(/1\.?700,00\s€/);
    });

    it('ganancia en verde y pérdida en rojo', () => {
        const { unmount } = render(<PortfolioSummary summary={summary()} />);
        expect(cardValue('Ganancia/Pérdida')).toHaveClass('text-good');
        unmount();
        render(<PortfolioSummary summary={summary({ totalGain: -50, totalGainPercent: -5, holdings: [holding({ gain: -50, gainPercent: -5 })] })} />);
        expect(cardValue('Ganancia/Pérdida')).toHaveClass('text-bad');
        expect(cardValue('Ganancia/Pérdida').textContent).toMatch(/^-/);
    });

    it('sin base de coste (F2): coste, G/P y ganancia sobre coste son hueco discreto, nunca 0,00 ni N/D', () => {
        render(
            <PortfolioSummary
                summary={summary({ totalCost: 0, totalGain: 0, totalGainPercent: 0, holdings: [holding({ cost: 0, gain: 0, gainPercent: 0 })] })}
            />,
        );
        expect(cardValue('Coste de las posiciones')).toHaveTextContent(/^—$/);
        expect(cardValue('Ganancia/Pérdida')).toHaveTextContent(/^—$/);
        expect(screen.getByText('Ganancia sobre coste').nextElementSibling).toHaveTextContent(/^—$/);
        expect(screen.queryByText(/0,00\s?%/)).not.toBeInTheDocument();
    });

    it('cartera vacía (F31): sin "+0,00 %" en verde', () => {
        render(<PortfolioSummary summary={summary({ holdings: [], totalValue: 0, totalCost: 0, totalGain: 0, totalGainPercent: 0, equityValue: 0, cash: 0 })} />);
        expect(screen.getByText('Ganancia sobre coste').nextElementSibling).toHaveTextContent(/^—$/);
        expect(screen.getByText('Ganancia sobre coste').nextElementSibling).not.toHaveClass('text-good');
    });

    it('cartera vacía sin caja: Valor total es hueco discreto, no 0,00 EUR ni N/D, y sin línea de patrimonio', () => {
        render(<PortfolioSummary summary={summary({ holdings: [], totalValue: 0, totalCost: 0, totalGain: 0, totalGainPercent: 0, equityValue: 0, cash: 0 })} />);
        expect(cardValue('Valor total (neto)')).toHaveTextContent(/^—$/);
        expect(screen.queryByText(/= patrimonio/)).not.toBeInTheDocument();
    });

    it('sin posiciones pero con caja: el valor total (la caja) sigue siendo un dato', () => {
        render(<PortfolioSummary summary={summary({ holdings: [], totalValue: 500, totalCost: 0, totalGain: 0, totalGainPercent: 0, equityValue: 0, cash: 500 })} />);
        expect(cardValue('Valor total (neto)').textContent).toMatch(/500,00\s€/);
        expect(screen.getByText(/= patrimonio/)).toBeInTheDocument();
    });

    it('avisa de lo que los totales excluyen (FX ausente y valoración en suspensión)', () => {
        render(
            <PortfolioSummary
                summary={summary({
                    status: 'incomplete_fx',
                    missingFx: [{ currency: 'HKD' }],
                    valuationHold: [{ ticker: 'KRKNF', reason: 'split', effective_date: null }],
                })}
            />,
        );
        expect(screen.queryByText(/excluyen 1 saldo/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.getByText(/excluyen 1 saldo o posición sin tipo de cambio válido/)).toBeInTheDocument();
        expect(screen.getByText(/valoración pendiente tras un split.*\(KRKNF\)/)).toBeInTheDocument();
    });
});

describe('PortfolioSummary: posiciones fuera del coste', () => {
    it('dice cuántas posiciones quedan fuera de coste y rendimiento', () => {
        render(<PortfolioSummary summary={summary({ totalsExcluded: 2, holdings: [holding(), holding({ symbol: 'NOFX', fxMissing: true, valueMissing: true })] })} />);
        expect(screen.getByText(/No incluye 2 posiciones sin precio, tipo de cambio o en revisión/)).toBeInTheDocument();
    });
    it('sin exclusiones no añade la nota', () => {
        render(<PortfolioSummary summary={summary()} />);
        expect(screen.queryByText(/No incluye/)).toBeNull();
    });
});

describe('PortfolioSummary: ámbito visible (discrepancia A23)', () => {
    it('declara el ámbito junto al total: cartera real, suma de carteras y nº de filas', () => {
        render(<PortfolioSummary summary={summary({ holdings: [holding(), holding({ symbol: 'MSFT' })] })} />);
        expect(screen.getByTestId('portfolio-scope')).toHaveTextContent(
            'Cartera real de tu cuenta · suma todas tus carteras · 2 posiciones',
        );
        expect(screen.queryByTestId('portfolio-duplicate-positions')).toBeNull();
    });

    it('empresa con varias filas: avisa de que el total las suma todas (no escala en silencio)', () => {
        render(
            <PortfolioSummary
                summary={summary({
                    holdings: [holding({ symbol: 'ASTS' }), holding({ symbol: 'ASTS' }), holding({ symbol: 'MSFT' })],
                })}
            />,
        );
        expect(screen.queryByTestId('portfolio-duplicate-positions')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información: Coste de las posiciones/ }));
        expect(screen.getByTestId('portfolio-duplicate-positions')).toHaveTextContent(/más de una fila para ASTS/);
        expect(screen.getByTestId('portfolio-scope')).toHaveTextContent('3 posiciones');
    });
});

describe('PortfolioSummary hideTotals (Resumen sin duplicados)', () => {
    it('oculta valor total, rendimiento y ganancia (ya van en el resumen fijo), conserva coste y ámbito', () => {
        render(<PortfolioSummary summary={summary({ valuedAt: '2026-12-03T17:30:00+00:00' })} hideTotals />);
        expect(screen.queryByText('Valor total (neto)')).not.toBeInTheDocument();
        expect(screen.queryByText('Ganancia sobre coste')).not.toBeInTheDocument();
        // La ganancia en euros es la sublínea de la rentabilidad de
        // PortfolioAtAGlance: su tarjeta la repetía en la misma pantalla.
        expect(screen.queryByText('Ganancia/Pérdida')).not.toBeInTheDocument();
        expect(cardValue('Coste de las posiciones')).toHaveTextContent(money(1000));
        // Fecha única: el as-of vive en PortfolioAtAGlance; aquí no se repite el instante de cálculo.
        expect(screen.queryByTestId('portfolio-valued-at')).not.toBeInTheDocument();
        expect(screen.getByTestId('portfolio-scope')).toBeInTheDocument();
    });
});
