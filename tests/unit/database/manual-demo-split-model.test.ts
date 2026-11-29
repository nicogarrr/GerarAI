// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { ManualDemoTrade } from '@/database/models/manual-demo.model';

const base = {
    userId: 'u1', clientOrderId: 'split-0001', kind: 'split', symbol: 'SAN', name: 'SAN',
    side: 'buy', openClose: 'open', quantity: 2, splitNew: 2, splitOld: 1, status: 'filled',
    fillPrice: null, currency: 'EUR', fee: 0, fillSource: 'manual-simulado', executedAt: new Date(1_700_000_000_000),
};
const check = (patch: Record<string, unknown>) => new ManualDemoTrade({ ...base, ...patch }).validate();

describe('ManualDemoTrade kind split', () => {
    it('un split válido pasa', async () => { await expect(check({})).resolves.toBeUndefined(); });
    it('filled con fillPrice se rechaza', async () => { await expect(check({ fillPrice: 123 })).rejects.toThrow(/fillPrice/); });
    it('rejected con fillPrice se rechaza (no se salta la guarda)', async () => {
        await expect(check({ status: 'rejected', fillPrice: 5, executedAt: null })).rejects.toThrow(/fillPrice/);
    });
    it('comisión distinta de 0 se rechaza', async () => { await expect(check({ fee: 20 })).rejects.toThrow(/comisión/); });
    it('datos fx o contrato se rechazan', async () => {
        await expect(check({ fxFrom: 'EUR', fxTo: 'USD' })).rejects.toThrow(/fx/);
        await expect(check({ contract: { underlying: 'SAN' } })).rejects.toThrow(/contrato/);
    });
    it('quantity debe igualar splitNew', async () => { await expect(check({ quantity: 3 })).rejects.toThrow(/splitNew/); });
    it('razón inválida o 1:1 se rechaza', async () => {
        await expect(check({ splitNew: 1, splitOld: 1, quantity: 1 })).rejects.toThrow(/razón/);
        await expect(check({ splitNew: 2, splitOld: 0 })).rejects.toThrow(/razón/);
    });
    it('filled sin executedAt se rechaza; rejected sin fecha pasa', async () => {
        await expect(check({ executedAt: null })).rejects.toThrow(/executedAt/);
        await expect(check({ status: 'rejected', executedAt: null })).resolves.toBeUndefined();
    });
});

describe('ManualDemoTrade validaciones cruzadas (fx, opción, acción)', () => {
    const stock = { ...base, kind: 'accion', quantity: 5, splitNew: null, splitOld: null, fillPrice: 4 };
    const contract = { underlying: 'AAPL', callPut: 'call', strike: 200, expiry: '2026-12-18', multiplier: 100, deliverable: 'acciones', adjusted: false };
    const run = (d: Record<string, unknown>) => new ManualDemoTrade(d).validate();

    it('acción válida pasa; con contrato, sin precio o sin fecha se rechaza', async () => {
        await expect(run(stock)).resolves.toBeUndefined();
        await expect(run({ ...stock, contract })).rejects.toThrow(/contrato/);
        await expect(run({ ...stock, fillPrice: null })).rejects.toThrow(/fillPrice/);
        await expect(run({ ...stock, executedAt: null })).rejects.toThrow(/executedAt/);
    });
    it('acción rejected con precio se rechaza y sin precio pasa', async () => {
        await expect(run({ ...stock, status: 'rejected', executedAt: null })).rejects.toThrow(/rejected/);
        await expect(run({ ...stock, status: 'rejected', executedAt: null, fillPrice: null })).resolves.toBeUndefined();
    });
    it('opción válida pasa; sin contrato o strike inválido se rechaza', async () => {
        const opt = { ...stock, kind: 'opcion', quantity: 1, contract };
        await expect(run(opt)).resolves.toBeUndefined();
        await expect(run({ ...opt, contract: null })).rejects.toThrow(/contrato/);
        await expect(run({ ...opt, contract: { ...contract, strike: 0 } })).rejects.toThrow(/contrato/);
    });
    it('fx válida pasa; sin divisas, misma divisa o tipo <=0 se rechaza; importe decimal permitido', async () => {
        const fx = { ...stock, kind: 'fx', quantity: 50.5, fillPrice: 1.1, fxFrom: 'EUR', fxTo: 'USD' };
        await expect(run(fx)).resolves.toBeUndefined();
        await expect(run({ ...fx, fxFrom: null })).rejects.toThrow(/fxFrom/);
        await expect(run({ ...fx, fxTo: 'EUR' })).rejects.toThrow(/dinero/);
        await expect(run({ ...fx, fillPrice: -1 })).rejects.toThrow(/tipo de cambio/);
    });
    it('acción con cantidad no entera se rechaza; filled sin divisa se rechaza', async () => {
        await expect(run({ ...stock, quantity: 1.5 })).rejects.toThrow();
        await expect(run({ ...stock, currency: undefined })).rejects.toThrow();
    });
});
