// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
    brokerFileProblem,
    brokerLabel,
    chunkBrokerItems,
    sortBrokerItems,
    summarizeBrokerPreview,
    summaryFromReconciliation,
    type BrokerPreviewItem,
} from '@/lib/portfolio/broker-import';

function leg(partial: Partial<BrokerPreviewItem>): BrokerPreviewItem {
    return {
        row_number: 2, ticker: 'US0378331005', date: '2025-01-03', action: 'buy',
        quantity: 10, price: 100, fees: 1, currency: 'EUR', ...partial,
    };
}

describe('broker-import', () => {
    it('etiqueta los 5 formatos y deja el generico sin etiqueta', () => {
        expect(brokerLabel({ broker: 'trade_republic' })).toBe('Trade Republic');
        expect(brokerLabel({ broker: 'degiro_account' })).toContain('DEGIRO');
        expect(brokerLabel({ broker: 'myinvestor_fondos' })).toContain('MyInvestor');
        expect(brokerLabel({ broker: 'xtb_cash_operations' })).toContain('XTB');
        expect(brokerLabel({ broker: 'ibkr_activity_statement' })).toContain('Interactive Brokers');
        expect(brokerLabel({ broker: 'indexa_finizens_transacciones' })).toContain('Indexa');
        expect(brokerLabel({ broker: 'ing_movimientos' })).toContain('ING');
        expect(brokerLabel({ broker: 'norma43_movimientos' })).toContain('Renta 4');
        expect(brokerLabel({ broker: 'banca_es_movimientos' })).toContain('Spanish bank');
        expect(brokerLabel({ ticker: 'ticker' })).toBeNull();
    });

    it('concilia posiciones y caja de las patas por divisa', () => {
        const summary = summarizeBrokerPreview([
            leg({}),
            leg({ row_number: 3, action: 'sell', quantity: 4, price: 110, fees: 1, date: '2025-02-04' }),
            leg({ row_number: 4, action: 'dividend', quantity: 1, price: 25, fees: 0, currency: 'USD', date: '2025-02-01' }),
            leg({ row_number: 5, action: 'withholding', quantity: 1, price: 3.75, fees: 0, currency: 'USD', date: '2025-02-01' }),
            leg({ row_number: 6, action: 'fee', quantity: 1, price: 2, fees: 0, date: '2025-01-03' }),
        ]);
        expect(summary.positions).toEqual([
            { ticker: 'US0378331005', currency: 'EUR', quantityDelta: 6, legs: 2 },
        ]);
        // EUR: -(10x100+1) + (4x110-1) - 2 = -564; USD: 25 - 3,75 = 21,25
        expect(summary.cash).toEqual([
            { currency: 'EUR', amount: -564 },
            { currency: 'USD', amount: 21.25 },
        ]);
        expect(summary.dateFrom).toBe('2025-01-03');
        expect(summary.dateTo).toBe('2025-02-04');
        expect(summary.legs).toBe(5);
    });

    it('confirma en un solo lote atomico de hasta 20000 patas sin partir identicas', () => {
        const items = Array.from({ length: 4501 }, (_, i) => leg({ row_number: i + 2, price: 100 + i }));
        expect(chunkBrokerItems(items).map((c) => c.length)).toEqual([4501]);
        const max = Array.from({ length: 20_000 }, (_, i) => leg({ row_number: i + 2, price: 100 + i }));
        expect(chunkBrokerItems(max).map((c) => c.length)).toEqual([20_000]);
        expect(chunkBrokerItems([])).toEqual([]);
        // Dos compras identicas legitimas a caballo del corte: el contador
        // de ocurrencias del backend vive por lote, partirlas perderia la
        // segunda como «duplicada». La racha pasa entera al lote siguiente.
        const twins = [
            leg({ row_number: 2, price: 50 }),
            leg({ row_number: 3, price: 60 }),
            leg({ row_number: 4 }),
            leg({ row_number: 5 }),
            leg({ row_number: 6, price: 70 }),
        ];
        expect(chunkBrokerItems(twins, 3).map((c) => c.map((i) => i.row_number)))
            .toEqual([[2, 3], [4, 5, 6]]);
        // Con external_ref la identidad es (ref, accion, valor): parciales
        // DEGIRO del mismo ID Orden tampoco se parten entre lotes.
        const partials = [
            leg({ row_number: 2, price: 50 }),
            leg({ row_number: 3, quantity: 4, external_ref: 'o1' }),
            leg({ row_number: 4, quantity: 6, external_ref: 'o1' }),
        ];
        expect(chunkBrokerItems(partials, 2).map((c) => c.map((i) => i.row_number)))
            .toEqual([[2], [3, 4]]);
    });

    it('ordena cronologico antes de trocear: la compra entra antes que su venta', () => {
        const sell = leg({ row_number: 2, action: 'sell', date: '2025-02-04' });
        const buy = leg({ row_number: 3, action: 'buy', date: '2025-01-03' });
        const sameDaySell = leg({ row_number: 4, action: 'sell', date: '2025-01-03' });
        expect(sortBrokerItems([sell, sameDaySell, buy]).map((i) => i.row_number))
            .toEqual([3, 4, 2]);
        expect(chunkBrokerItems(sortBrokerItems([sell, buy]), 1).map((c) => c[0].action))
            .toEqual(['buy', 'sell']);
    });

    it('usa la conciliacion del backend sin recalcular', () => {
        const summary = summaryFromReconciliation({
            positions: [{ ticker: 'AAA', currency: 'EUR', quantity_delta: 6, legs: 2 }],
            cash: [{ currency: 'EUR', amount: -564 }],
            statement_cash: [{ currency: 'EUR', amount: 9098.75, as_of: '2025-03-16', source: 'degiro_account_saldo' }],
            date_from: '2025-01-03', date_to: '2025-02-04', legs: 5,
            rows_without_leg: 1, cash_is_statement_balance: false, note: 'x',
        });
        expect(summary.positions[0].quantityDelta).toBe(6);
        expect(summary.cash).toEqual([{ currency: 'EUR', amount: -564 }]);
        expect(summary.statementCash).toEqual([
            { currency: 'EUR', amount: 9098.75, asOf: '2025-03-16' },
        ]);
        expect(summary.legs).toBe(5);
    });

    it('rechaza fichero vacio, enorme o de otra extension', () => {
        expect(brokerFileProblem({ name: 'tr.csv', size: 0 })).toBe('empty');
        expect(brokerFileProblem({ name: 'tr.csv', size: 11 * 1024 * 1024 })).toBe('tooBig');
        // Limite unico UI/action: 3,5 MB (la action corta en 4 MB); un
        // extracto de 5 MB ya no pasa la UI para morir en la action.
        expect(brokerFileProblem({ name: 'tr.csv', size: 5 * 1024 * 1024 })).toBe('tooBig');
        expect(brokerFileProblem({ name: 'tr.csv', size: 3 * 1024 * 1024 })).toBeNull();
        // Borde exacto del limite unico (#8223): 3,5 MB entra, no se rechaza.
        expect(brokerFileProblem({ name: 'tr.csv', size: 3.5 * 1024 * 1024 })).toBeNull();
        expect(brokerFileProblem({ name: 'tr.pdf', size: 10 })).toBe('extension');
        expect(brokerFileProblem({ name: 'Operaciones.xls', size: 10 })).toBeNull();
        expect(brokerFileProblem({ name: 'report.XLSX', size: 10 })).toBeNull();
        // Norma 43 de Renta 4 es .TXT; el limite unico de subida es 3,5 MB.
        expect(brokerFileProblem({ name: 'movimientos.txt', size: 10 })).toBeNull();
        expect(brokerFileProblem({ name: 'movimientos.txt', size: 11 * 1024 * 1024 })).toBe('tooBig');
    });
});
