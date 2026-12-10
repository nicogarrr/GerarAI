// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { computeManualDemoAccount } from '@/lib/paper-trading/accounting';
import type { Fill, FxConversion, Instrument } from '@/lib/paper-trading/types';

const SAN: Instrument = { kind: 'accion', symbol: 'SAN', name: 'Banco Santander' };
const CALL: Instrument = {
    kind: 'opcion',
    contract: { underlying: 'AAPL', callPut: 'call', strike: 200, expiry: '2026-12-18', multiplier: 100, deliverable: 'acciones', adjusted: false },
    name: 'AAPL 2026-12-18 200 Call',
};

let seq = 0;
function fill(patch: Partial<Fill>): Fill {
    seq += 1;
    return {
        instrument: SAN, side: 'buy', openClose: 'open', quantity: 10, price: 4,
        currency: 'EUR', fee: 0, executedAt: 1_700_000_000_000 + seq * 1000,
        source: 'manual-simulado', clientOrderId: `ord-${seq}`, ...patch,
    };
}
function fx(patch: Partial<FxConversion>): FxConversion {
    seq += 1;
    return {
        kind: 'fx', from: 'EUR', to: 'USD', amountFrom: 100, rate: 1.1,
        executedAt: 1_700_000_000_000 + seq * 1000, source: 'manual-simulado',
        clientOrderId: `fx-${seq}`, ...patch,
    };
}

describe('computeManualDemoAccount - cash y posiciones', () => {
    it('sin movimientos devuelve el saldo inicial y ninguna posición', () => {
        const state = computeManualDemoAccount({ EUR: 100_000, USD: 0 }, []);
        expect(state.cashByCurrency).toEqual({ EUR: 100_000, USD: 0 });
        expect(state.positions).toEqual([]);
        expect(state.violations).toEqual([]);
        expect(state.realizedPnlByCurrency).toEqual({ EUR: 0, USD: 0 });
    });

    it('una compra descuenta importe + comisión y abre posición con coste medio', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fill({ quantity: 10, price: 4, fee: 5 })]);
        expect(state.cashByCurrency.EUR).toBe(955);
        expect(state.positions).toHaveLength(1);
        expect(state.positions[0]).toMatchObject({ instrumentKey: 'A:SAN', quantity: 10, avgCost: 4, realizedPnl: 0, currency: 'EUR', kind: 'accion' });
    });

    it('una venta cierra lotes FIFO y calcula la PyG realizada por divisa', () => {
        const state = computeManualDemoAccount({ EUR: 10_000, USD: 0 }, [
            fill({ quantity: 10, price: 4 }),
            fill({ quantity: 10, price: 5 }),
            fill({ side: 'sell', openClose: 'close', quantity: 15, price: 6 }),
        ]);
        // PyG: 10*(6-4) + 5*(6-5) = 25; quedan 5 acciones a coste 5.
        expect(state.realizedPnlByCurrency.EUR).toBe(25);
        expect(state.positions).toHaveLength(1);
        expect(state.positions[0]).toMatchObject({ quantity: 5, avgCost: 5, realizedPnl: 25 });
        // Cash: 10000 - 40 - 50 + 90 = 10000.
        expect(state.cashByCurrency.EUR).toBe(10_000);
    });

    it('una venta con comisión la descuenta del cash abonado', () => {
        const state = computeManualDemoAccount({ EUR: 100, USD: 0 }, [
            fill({ quantity: 10, price: 9, fee: 10 }),
            fill({ side: 'sell', openClose: 'close', quantity: 10, price: 9, fee: 5 }),
        ]);
        expect(state.cashByCurrency.EUR).toBe(85);
        expect(state.positions).toEqual([]);
    });
});

describe('computeManualDemoAccount - defensa del libro (violations)', () => {
    it('una compra sin saldo no se aplica y queda en violations', () => {
        const state = computeManualDemoAccount({ EUR: 50, USD: 0 }, [fill({ quantity: 100, price: 4 })]);
        expect(state.cashByCurrency.EUR).toBe(50);
        expect(state.positions).toEqual([]);
        expect(state.violations).toHaveLength(1);
        expect(state.violations[0]).toContain('saldo EUR insuficiente');
    });

    it('una sobreventa se rechaza entera: ni cash ni lotes se mueven', () => {
        const state = computeManualDemoAccount({ EUR: 10_000, USD: 0 }, [
            fill({ quantity: 10, price: 4 }),
            fill({ side: 'sell', openClose: 'close', quantity: 25, price: 6 }),
        ]);
        expect(state.cashByCurrency.EUR).toBe(9_960);
        expect(state.positions[0]).toMatchObject({ quantity: 10, avgCost: 4 });
        expect(state.violations[0]).toContain('pedida x25, posición x10');
    });

    it('una venta cuya comisión no cabe tras abonar el importe se rechaza entera', () => {
        const state = computeManualDemoAccount({ EUR: 50, USD: 0 }, [
            fill({ quantity: 5, price: 9, fee: 5 }),
            fill({ side: 'sell', openClose: 'close', quantity: 5, price: 1, fee: 10 }),
        ]);
        expect(state.cashByCurrency.EUR).toBe(0);
        expect(state.positions[0]).toMatchObject({ quantity: 5, avgCost: 9 });
        expect(state.violations[0]).toContain('comisión 10 supera el efectivo disponible');
    });

    it('EUR y USD NO se cruzan en el mismo FIFO aunque sea el mismo símbolo', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 4, currency: 'EUR' }),
            fill({ side: 'sell', openClose: 'close', quantity: 5, price: 4, currency: 'USD' }),
        ]);
        expect(state.positions).toHaveLength(1);
        expect(state.positions[0].currency).toBe('EUR');
        expect(state.violations[0]).toContain('USD|A:SAN');
    });
});

describe('computeManualDemoAccount - ordenación FIFO', () => {
    it('ordena por executedAt aunque el array llegue desordenado', () => {
        const buy = fill({ quantity: 10, price: 4, executedAt: 1_000 });
        const sell = fill({ side: 'sell', openClose: 'close', quantity: 5, price: 6, executedAt: 2_000 });
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [sell, buy]);
        expect(state.violations).toEqual([]);
        expect(state.realizedPnlByCurrency.EUR).toBe(10);
        expect(state.positions[0].quantity).toBe(5);
    });

    it('desempata executedAt iguales por tiebreak, no por el orden del array', () => {
        // Dos compras al mismo instante: el tiebreak menor es el lote más antiguo.
        const barato = fill({ quantity: 5, price: 4, executedAt: 1_000, tiebreak: 10 });
        const caro = fill({ quantity: 5, price: 8, executedAt: 1_000, tiebreak: 20 });
        const sell = fill({ side: 'sell', openClose: 'close', quantity: 5, price: 10, executedAt: 2_000 });
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [caro, sell, barato]);
        // FIFO real: cierra el lote de 4 (tiebreak 10), no el de 8.
        expect(state.realizedPnlByCurrency.EUR).toBe(30);
        expect(state.positions[0]).toMatchObject({ quantity: 5, avgCost: 8 });
    });
});

describe('computeManualDemoAccount - conversión fx manual', () => {
    it('mueve saldo entre divisas aplicando el tipo introducido', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fx({ amountFrom: 100, rate: 1.1 })]);
        expect(state.cashByCurrency).toEqual({ EUR: 900, USD: 110 });
        expect(state.violations).toEqual([]);
    });

    it('rechaza convertir una divisa en sí misma (crearía dinero)', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fx({ from: 'EUR', to: 'EUR' })]);
        expect(state.cashByCurrency.EUR).toBe(1000);
        expect(state.violations[0]).toContain('divisa origen y destino iguales');
    });

    it.each([
        ['importe 0', { amountFrom: 0 }],
        ['importe negativo', { amountFrom: -5 }],
        ['importe NaN', { amountFrom: NaN }],
        ['tipo 0', { rate: 0 }],
        ['tipo negativo', { rate: -1.2 }],
        ['tipo NaN', { rate: NaN }],
    ])('rechaza fx con %s', (_etiqueta, patch) => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fx(patch)]);
        expect(state.cashByCurrency).toEqual({ EUR: 1000, USD: 0 });
        expect(state.violations[0]).toContain('importe o tipo inválido');
    });

    it('rechaza fx sin saldo suficiente en la divisa origen', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fx({ amountFrom: 2000 })]);
        expect(state.cashByCurrency).toEqual({ EUR: 1000, USD: 0 });
        expect(state.violations[0]).toContain('saldo EUR insuficiente');
    });
});

describe('computeManualDemoAccount - opciones (multiplicador 100)', () => {
    it('la prima se multiplica por 100 al comprar y la PyG al cerrar', () => {
        const state = computeManualDemoAccount({ EUR: 0, USD: 10_000 }, [
            fill({ instrument: CALL, quantity: 1, price: 2, currency: 'USD', fee: 1 }),
            fill({ instrument: CALL, side: 'sell', openClose: 'close', quantity: 1, price: 3, currency: 'USD', fee: 1 }),
        ]);
        // Compra: -(2*100 + 1) = -201. Venta: +(3*100 - 1) = +299.
        expect(state.cashByCurrency.USD).toBe(10_000 - 201 + 299);
        expect(state.realizedPnlByCurrency.USD).toBe(100);
        expect(state.positions).toEqual([]);
    });

    it('una posición de opción abierta muestra coste medio por acción (sin multiplicador)', () => {
        const state = computeManualDemoAccount({ EUR: 0, USD: 10_000 }, [
            fill({ instrument: CALL, quantity: 2, price: 2, currency: 'USD' }),
        ]);
        expect(state.positions[0]).toMatchObject({ kind: 'opcion', quantity: 2, avgCost: 2, name: 'AAPL 2026-12-18 200 Call' });
        expect(state.positions[0].instrumentKey).toBe('O:AAPL:2026-12-18:call:200:100');
    });
});

describe('computeManualDemoAccount - presentación de posiciones', () => {
    it('ordena las posiciones por instrumentKey y no inventa posiciones cerradas', () => {
        const state = computeManualDemoAccount({ EUR: 100_000, USD: 0 }, [
            fill({ instrument: { kind: 'accion', symbol: 'ZZZ', name: 'Zeta' }, quantity: 1, price: 10 }),
            fill({ instrument: SAN, quantity: 1, price: 10 }),
            fill({ instrument: SAN, side: 'sell', openClose: 'close', quantity: 1, price: 10 }),
        ]);
        expect(state.positions.map((p) => p.instrumentKey)).toEqual(['A:ZZZ']);
    });
});

describe('computeManualDemoAccount - split de acciones', () => {
    const split = (patch: Partial<import('@/lib/paper-trading/types').SplitAdjustment>) => {
        seq += 1;
        return {
            kind: 'split' as const, symbol: 'SAN', ratioNew: 2, ratioOld: 1,
            executedAt: 1_700_000_000_000 + seq * 1000, source: 'manual-simulado' as const,
            clientOrderId: `split-${seq}`, ...patch,
        };
    };

    it('split 2:1 duplica cantidad, reduce el coste a la mitad y no mueve efectivo ni PyG', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fill({ quantity: 10, price: 8 }), split({})]);
        expect(state.positions[0]).toMatchObject({ quantity: 20, avgCost: 4, realizedPnl: 0 });
        expect(state.cashByCurrency.EUR).toBe(920);
        expect(state.violations).toEqual([]);
    });

    it('vender tras el split usa el coste ajustado en el FIFO', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 8 }), split({}),
            fill({ side: 'sell', openClose: 'close', quantity: 20, price: 5 }),
        ]);
        expect(state.realizedPnlByCurrency.EUR).toBe(20);
        expect(state.positions).toEqual([]);
    });

    it('una compra posterior al split no se reescala', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 8 }), split({}), fill({ quantity: 5, price: 4 }),
        ]);
        expect(state.positions[0]).toMatchObject({ quantity: 25, avgCost: 4 });
    });

    it('contrasplit que deja fracciones se rechaza visible y no cambia la posición', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 15, price: 2 }), split({ ratioNew: 1, ratioOld: 10 }),
        ]);
        expect(state.positions[0]).toMatchObject({ quantity: 15, avgCost: 2 });
        expect(state.violations.join(' ')).toContain('fraccionarias');
    });

    it('contrasplit exacto 1:10 funciona', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 100, price: 1 }), split({ ratioNew: 1, ratioOld: 10 }),
        ]);
        expect(state.positions[0]).toMatchObject({ quantity: 10, avgCost: 10 });
    });

    it('razón inválida o 1:1 queda en violations', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 4 }), split({ ratioNew: 1, ratioOld: 1 }), split({ ratioNew: 0, ratioOld: 1 }),
        ]);
        expect(state.positions[0].quantity).toBe(10);
        expect(state.violations).toHaveLength(2);
    });

    it('split de otro símbolo no toca la posición y avisa si hay opciones abiertas del subyacente', () => {
        const other = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [fill({ quantity: 10, price: 4 }), split({ symbol: 'BBVA' })]);
        expect(other.positions[0].quantity).toBe(10);
        const opt = computeManualDemoAccount({ EUR: 0, USD: 10_000 }, [
            fill({ instrument: CALL, quantity: 1, price: 2, currency: 'USD' }), split({ symbol: 'AAPL' }),
        ]);
        expect(opt.violations.join(' ')).toContain('opciones abiertas');
    });
});

describe('split: mensajes de violation vía i18n', () => {
    it('salen en español y se traducen al inglés', async () => {
        const { paperTradingMessage } = await import('@/lib/paper-trading/messages-en');
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 15, price: 2 }),
            { kind: 'split', symbol: 'SAN', ratioNew: 1, ratioOld: 10, executedAt: 1_800_000_000_000, source: 'manual-simulado', clientOrderId: 'sp-es-1' },
            { kind: 'split', symbol: 'SAN', ratioNew: 1, ratioOld: 1, executedAt: 1_800_000_001_000, source: 'manual-simulado', clientOrderId: 'sp-es-2' },
        ]);
        expect(state.violations[0]).toBe('split sp-es-1 (SAN): 1:10 dejaría acciones fraccionarias; no aplicado');
        expect(paperTradingMessage(state.violations[0], 'en')).toBe('split sp-es-1 (SAN): 1:10 would leave fractional shares; not applied');
        expect(paperTradingMessage(state.violations[1], 'en')).toBe('split sp-es-2 (SAN): invalid ratio 1:1; not applied');
        const opt = computeManualDemoAccount({ EUR: 0, USD: 10_000 }, [
            fill({ instrument: CALL, quantity: 1, price: 2, currency: 'USD' }),
            { kind: 'split', symbol: 'AAPL', ratioNew: 2, ratioOld: 1, executedAt: 1_800_000_000_000, source: 'manual-simulado', clientOrderId: 'sp-es-3' },
        ]);
        expect(paperTradingMessage(opt.violations[0], 'en')).toContain('open options on AAPL');
    });
});

describe('split sin posición en su fecha', () => {
    it('queda en violations (es y en) y no cambia nada', async () => {
        const { paperTradingMessage } = await import('@/lib/paper-trading/messages-en');
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            { kind: 'split', symbol: 'SAN', ratioNew: 2, ratioOld: 1, executedAt: 1_700_000_000_000, source: 'manual-simulado', clientOrderId: 'np-1' },
            fill({ quantity: 10, price: 4, executedAt: 1_800_000_000_000 }),
        ]);
        expect(state.positions[0]).toMatchObject({ quantity: 10, avgCost: 4 });
        expect(state.violations[0]).toBe('split np-1 (SAN): no hay posición abierta en esa fecha; no aplicado');
        expect(paperTradingMessage(state.violations[0], 'en')).toBe('split np-1 (SAN): position not open on that date; not applied');
    });
});

describe('computeManualDemoAccount - desempate sin tiebreak (lectura no persistida)', () => {
    it('a executedAt igual y sin tiebreak manda el orden del array (índice)', () => {
        // Cobertura del fallback `?? index`: sin tiebreak persistido el
        // desempate estable es la posición en el array de entrada.
        const caro = fill({ quantity: 5, price: 8, executedAt: 1_000 });
        const barato = fill({ quantity: 5, price: 4, executedAt: 1_000 });
        const sell = fill({ side: 'sell', openClose: 'close', quantity: 5, price: 10, executedAt: 2_000 });
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [caro, barato, sell]);
        // FIFO: cierra el primer lote del array (el de 8), no el más barato.
        expect(state.violations).toEqual([]);
        expect(state.realizedPnlByCurrency.EUR).toBe(10);
        expect(state.positions[0]).toMatchObject({ quantity: 5, avgCost: 4 });
    });
});

describe('computeManualDemoAccount - split con opción abierta del mismo subyacente', () => {
    const SAN_CALL: Instrument = {
        kind: 'opcion',
        contract: { underlying: 'SAN', callPut: 'call', strike: 5, expiry: '2026-12-18', multiplier: 100, deliverable: 'acciones', adjusted: false },
        name: 'SAN 2026-12-18 5 Call',
    };

    it('ajusta las acciones y avisa de que la opción NO se ajusta', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 4 }),
            fill({ instrument: SAN_CALL, quantity: 1, price: 0.5 }),
            split2({}),
        ]);
        // La acción se reescala; la opción queda como estaba y el aviso es visible.
        const accion = state.positions.find((p) => p.instrumentKey === 'A:SAN');
        const opcion = state.positions.find((p) => p.kind === 'opcion');
        expect(accion).toMatchObject({ quantity: 20, avgCost: 2 });
        expect(opcion).toMatchObject({ quantity: 1, avgCost: 0.5 });
        expect(state.violations.join(' ')).toContain('opciones abiertas');
    });

    it('split tras vender TODA la posición: no hay lotes que ajustar y avisa', () => {
        const state = computeManualDemoAccount({ EUR: 1000, USD: 0 }, [
            fill({ quantity: 10, price: 4 }),
            fill({ side: 'sell', openClose: 'close', quantity: 10, price: 6 }),
            split2({ clientOrderId: 'split-tras-cierre' }),
        ]);
        expect(state.positions).toEqual([]);
        // Cash: 1000 - 40 + 60; el split no mueve nada.
        expect(state.cashByCurrency.EUR).toBe(1020);
        expect(state.violations.join(' ')).toContain('no hay posición abierta');
    });
});

let split2Seq = 0;
function split2(patch: Partial<import('@/lib/paper-trading/types').SplitAdjustment>) {
    split2Seq += 1;
    return {
        kind: 'split' as const, symbol: 'SAN', ratioNew: 2, ratioOld: 1,
        executedAt: 1_900_000_000_000 + split2Seq * 1000, source: 'manual-simulado' as const,
        clientOrderId: `split-x-${split2Seq}`, ...patch,
    };
}
