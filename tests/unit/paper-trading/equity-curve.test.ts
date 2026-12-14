import { describe, expect, it } from 'vitest';

import { isPaperEquityCurveEnabled } from '@/lib/config/paper-equity-curve';
import { buildEquityCurve } from '@/lib/paper-trading/equity-curve';
import type { HistoryRow } from '@/components/paper-trading/submit';

let seq = 0;
function row(over: Partial<HistoryRow> = {}): HistoryRow {
    seq += 1;
    return {
        clientOrderId: `row-${seq}`,
        kind: 'accion',
        symbol: 'SAN',
        name: 'Banco Santander',
        side: 'buy',
        openClose: 'open',
        quantity: 10,
        status: 'filled',
        fillPrice: 4,
        currency: 'EUR',
        fee: 0,
        executedAt: 1_000_000 + seq * 1_000,
        rejectReason: null,
        createdAt: 1_000_000 + seq * 1_000,
        simulated: true,
        ...over,
    };
}

describe('flag de la curva de capital', () => {
    it('encendida por defecto y se apaga con 0/false/off', () => {
        expect(isPaperEquityCurveEnabled({})).toBe(true);
        expect(isPaperEquityCurveEnabled({ PAPER_EQUITY_CURVE_ENABLED: 'true' })).toBe(true);
        expect(isPaperEquityCurveEnabled({ PAPER_EQUITY_CURVE_ENABLED: ' 1 ' })).toBe(true);
        expect(isPaperEquityCurveEnabled({ PAPER_EQUITY_CURVE_ENABLED: '0' })).toBe(false);
        expect(isPaperEquityCurveEnabled({ PAPER_EQUITY_CURVE_ENABLED: 'false' })).toBe(false);
        expect(isPaperEquityCurveEnabled({ PAPER_EQUITY_CURVE_ENABLED: 'off' })).toBe(false);
    });
});

describe('buildEquityCurve', () => {
    it('compra y venta: el capital sigue al último precio registrado', () => {
        const curve = buildEquityCurve(
            [row(), row({ side: 'sell', openClose: 'close', quantity: 5, fillPrice: 6 })],
            { EUR: 1_000, USD: 0 },
        );
        expect(curve.skipped).toBe(0);
        expect(curve.series).toHaveLength(1);
        const eur = curve.series[0];
        // Inicial 1000; compra 10x4 -> efectivo 960 + posición 40 = 1000;
        // venta 5x6 -> efectivo 990 + 5x6 = 1020.
        expect(eur.points.map((point) => point.equity)).toEqual([1_000, 1_000, 1_020]);
        expect(eur.changePct).toBeCloseTo(2);
        expect(eur.maxDrawdownPct).toBe(0);
    });

    it('caída máxima desde el máximo previo', () => {
        const curve = buildEquityCurve(
            [
                row({ quantity: 100, fillPrice: 10 }),
                row({ side: 'sell', openClose: 'close', quantity: 50, fillPrice: 5 }),
            ],
            { EUR: 1_000, USD: 0 },
        );
        const eur = curve.series[0];
        // Tras vender a 5: efectivo 250 + 50x5 = 500, mitad del máximo.
        expect(eur.endEquity).toBe(500);
        expect(eur.maxDrawdownPct).toBeCloseTo(50);
        expect(eur.changePct).toBeCloseTo(-50);
    });

    it('EUR y USD van por separado, sin conversión implícita', () => {
        const curve = buildEquityCurve(
            [
                row({ kind: 'fx', symbol: 'EURUSD', name: 'Conversión manual EUR→USD', quantity: 200, fillPrice: 1.1 }),
                row({ symbol: 'NVDA', name: 'NVIDIA', currency: 'USD', quantity: 2, fillPrice: 100 }),
            ],
            { EUR: 1_000, USD: 0 },
        );
        const eur = curve.series.find((series) => series.currency === 'EUR')!;
        const usd = curve.series.find((series) => series.currency === 'USD')!;
        expect(eur.endEquity).toBe(800);
        expect(usd.endEquity).toBe(220);
        expect(usd.changePct).toBeNull();
    });

    it('rechazadas no mueven capital y lo que no cuadra se omite contándolo', () => {
        const curve = buildEquityCurve(
            [
                row({ status: 'rejected', fillPrice: null, executedAt: null }),
                row({ quantity: 1_000, fillPrice: 10 }), // sin saldo
                row({ side: 'sell', openClose: 'close', quantity: 5, fillPrice: 5 }), // sin posición
            ],
            { EUR: 1_000, USD: 0 },
        );
        expect(curve.skipped).toBe(2);
        expect(curve.series[0].points).toHaveLength(1);
        expect(curve.series[0].endEquity).toBe(1_000);
    });

    it('opciones con multiplicador 100 y split que reescala sin mover capital', () => {
        const curve = buildEquityCurve(
            [
                row({ kind: 'opcion', symbol: 'SAN', name: 'SAN CALL 5', quantity: 2, fillPrice: 1.5 }),
                row(),
                row({ kind: 'split', quantity: 2, fillPrice: null, splitNew: 2, splitOld: 1 }),
            ],
            { EUR: 1_000, USD: 0 },
        );
        const eur = curve.series[0];
        // Opción: 2x1,5x100=300 de efectivo a posición; acción 10x4=40.
        // El split duplica acciones y parte el precio: mismo capital.
        expect(eur.points.map((point) => point.equity)).toEqual([1_000, 1_000, 1_000, 1_000]);
        expect(curve.skipped).toBe(0);
    });

    it('sin operaciones solo existe la divisa con saldo inicial', () => {
        const curve = buildEquityCurve([], { EUR: 100_000, USD: 0 });
        expect(curve.series.map((series) => series.currency)).toEqual(['EUR']);
        expect(curve.series[0].changePct).toBe(0);
    });
});
