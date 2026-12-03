/**
 * Guard de registerManualDemoSplit sobre modelos en memoria.
 * Ejecución: node --import ./scripts/manual-demo-guard.loader.mjs --test scripts/manual-demo-split-guard.test.ts
 */
import { beforeEach, describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register('./manual-demo-guard.loader.mjs', import.meta.url);

// @ts-expect-error TS5097: la extensión .ts explícita la exige node --experimental-strip-types.
const actions = await import('../lib/actions/manual-demo.actions.ts');
const modelStub = (await import('@/database/models/manual-demo.model')) as unknown as {
    __reset(): void;
    __counts(): { accounts: number; trades: number };
    __snapshot(): { accounts: Array<Record<string, unknown>>; trades: Array<Record<string, unknown>> };
};

const USER = { id: 'split-user-1', email: 'split@demo.test', name: 'Split' };
const NOW = Date.now();
let seq = 0;
const oid = () => `split-order-${++seq}`;
const login = (u: typeof USER | null = USER) => { (globalThis as Record<string, unknown>).__MANUAL_DEMO_GUARD_USER__ = u; };
const buy = (over: Record<string, unknown> = {}) => ({
    instrument: { kind: 'accion', symbol: 'SAN', name: 'Santander' }, side: 'buy', quantity: 10, price: 8,
    currency: 'EUR', fee: 0, executedAt: NOW - 120_000, clientOrderId: oid(), ...over,
});
const split = (over: Record<string, unknown> = {}) => ({
    symbol: 'SAN', ratioNew: 2, ratioOld: 1, executedAt: NOW - 60_000, clientOrderId: oid(), ...over,
});

beforeEach(() => { modelStub.__reset(); seq = 0; login(); });

describe('registerManualDemoSplit', () => {
    it('sin sesión no toca la base de datos', async () => {
        login(null);
        const r = await actions.registerManualDemoSplit(split());
        assert.equal(r.ok, false);
        assert.deepEqual(modelStub.__counts(), { accounts: 0, trades: 0 });
    });

    it('entrada malformada señala el campo y no graba', async () => {
        const cases: Array<[unknown, string]> = [
            [null, 'split'],
            [split({ clientOrderId: 'x' }), 'clientOrderId'],
            [split({ symbol: '<b>' }), 'symbol'],
            [split({ symbol: 5 }), 'symbol'],
            [split({ ratioNew: 1.5 }), 'ratioNew'],
            [split({ ratioOld: 0 }), 'ratioNew'],
            [split({ ratioNew: 3, ratioOld: 3 }), 'ratioNew'],
            [split({ executedAt: NOW + 3_600_000 }), 'executedAt'],
        ];
        for (const [input, field] of cases) {
            const r = await actions.registerManualDemoSplit(input);
            assert.equal(r.ok, false);
            if (!r.ok) assert.equal(r.field, field);
        }
        assert.equal(modelStub.__counts().trades, 0);
    });

    it('2:1 sobre una posición abierta ajusta cantidad y coste sin mover efectivo', async () => {
        await actions.placeManualOrder(buy());
        const r = await actions.registerManualDemoSplit(split());
        assert.equal(r.ok, true);
        if (r.ok) {
            assert.equal(r.outcome, 'filled');
            const pos = r.state.positions.find((p: { instrumentKey: string }) => p.instrumentKey === 'A:SAN');
            assert.ok(pos);
            assert.equal(pos.quantity, 20);
            assert.equal(pos.avgCost, 4);
            assert.equal(r.state.cashEUR, 100_000 - 80);
        }
    });

    it('sin posición se rechaza y queda en el historial', async () => {
        const r = await actions.registerManualDemoSplit(split());
        assert.equal(r.ok, true);
        if (r.ok) { assert.equal(r.outcome, 'rejected'); assert.match(r.reason ?? '', /No hay posición abierta en SAN/); }
        assert.equal(modelStub.__snapshot().trades.filter((t) => t.kind === 'split' && t.status === 'rejected').length, 1);
    });

    it('contrasplit que dejaría fracciones se rechaza entero', async () => {
        await actions.placeManualOrder(buy({ quantity: 15 }));
        const r = await actions.registerManualDemoSplit(split({ ratioNew: 1, ratioOld: 10 }));
        assert.equal(r.ok, true);
        if (r.ok) assert.equal(r.outcome, 'rejected');
        const st = await actions.getManualDemoAccount();
        assert.equal(st.ok, true);
        if (st.ok) {
            const pos = st.state.positions.find((p: { instrumentKey: string }) => p.instrumentKey === 'A:SAN');
            assert.ok(pos);
            assert.equal(pos.quantity, 15);
        }
    });

    it('reintento con el mismo id y payload es duplicate; con otro payload, error', async () => {
        await actions.placeManualOrder(buy());
        const input = split();
        await actions.registerManualDemoSplit(input);
        const again = await actions.registerManualDemoSplit(input);
        assert.equal(again.ok, true);
        if (again.ok) assert.equal(again.outcome, 'duplicate');
        for (const changed of [{ ratioNew: 3 }, { ratioOld: 3 }, { symbol: 'BBVA' }, { executedAt: NOW - 30_000 }]) {
            const other = await actions.registerManualDemoSplit({ ...input, ...changed });
            assert.equal(other.ok, false, JSON.stringify(changed));
            if (!other.ok) assert.equal(other.field, 'clientOrderId');
        }
        assert.equal(modelStub.__snapshot().trades.filter((t) => t.kind === 'split').length, 1);
    });

    it('un split fechado antes de la compra se rechaza (el libro se recalcula por fecha)', async () => {
        await actions.placeManualOrder(buy({ executedAt: NOW - 60_000 }));
        const r = await actions.registerManualDemoSplit(split({ executedAt: NOW - 600_000 }));
        assert.equal(r.ok, true);
        if (r.ok) assert.equal(r.outcome, 'rejected');
        assert.equal(modelStub.__snapshot().trades.filter((t) => t.kind === 'split' && t.status === 'filled').length, 0);
    });
});
