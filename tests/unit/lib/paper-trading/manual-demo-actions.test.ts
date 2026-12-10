// @vitest-environment node
/**
 * Tests de las acciones de servidor de la cuenta demo manual con Mongo
 * mockeado en memoria. El harness reproduce el CONTRATO del modelo:
 * índice único (userId, clientOrderId), versión condicional de la cuenta,
 * sesiones/transacciones ejecutando el callback y orden del libro por
 * (executedAt, createdAt, _id). La contabilidad y la validación son REALES.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Types } from 'mongoose';

const store = vi.hoisted(() => {
    type Doc = Record<string, any>;
    const state = { trades: [] as Doc[], accounts: new Map<string, Doc>(), seq: 0 };
    const matches = (doc: Doc, filter: Doc) => Object.entries(filter).every(([k, v]) => doc[k] === v);
    function thenable(get: () => unknown) {
        const q: any = {
            sort: () => q,
            session: () => q,
            lean: () => q,
            then: (res: (v: unknown) => unknown, rej?: (e: unknown) => unknown) => Promise.resolve().then(get).then(res, rej),
        };
        return q;
    }
    const ManualDemoTrade = {
        find: (filter: Doc) => thenable(() => state.trades.filter((d) => matches(d, filter))),
        findOne: (filter: Doc) => thenable(() => state.trades.find((d) => matches(d, filter)) ?? null),
        create: async (docs: Doc[]) => docs.map((doc) => {
            if (doc.clientOrderId && state.trades.some((d) => d.userId === doc.userId && d.clientOrderId === doc.clientOrderId)) {
                const err: any = new Error('E11000 duplicate key'); err.code = 11000; throw err;
            }
            state.seq += 1;
            const full = { ...doc, _id: new Types.ObjectId(state.seq.toString(16).padStart(24, '0')), createdAt: new Date(1_700_000_000_000 + state.seq * 1000) };
            state.trades.push(full);
            return full;
        }),
    };
    const ManualDemoAccount = {
        findOne: (filter: Doc) => thenable(() => state.accounts.get(filter.userId) ?? null),
        create: async (docs: Doc[]) => docs.map((doc) => {
            if (state.accounts.has(doc.userId)) { const err: any = new Error('E11000'); err.code = 11000; throw err; }
            const acc = { userId: doc.userId, version: 0, cashEUR: 0, cashUSD: 0 };
            state.accounts.set(doc.userId, acc);
            return acc;
        }),
        findOneAndUpdate: async (filter: Doc, update: Doc) => {
            const acc = state.accounts.get(filter.userId);
            if (!acc || acc.version !== filter.version) return null;
            Object.assign(acc, update.$set);
            acc.version += update.$inc?.version ?? 0;
            return acc;
        },
    };
    return { state, ManualDemoTrade, ManualDemoAccount };
});

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })) }));
vi.mock('@/database/mongoose', () => ({
    connectToDatabase: vi.fn(async () => ({
        startSession: async () => ({ withTransaction: async (fn: () => Promise<void>) => fn(), endSession: async () => {} }),
    })),
}));
vi.mock('@/database/models/manual-demo.model', () => ({
    MANUAL_DEMO_STARTING_CASH_EUR: 100_000,
    ManualDemoAccount: store.ManualDemoAccount,
    ManualDemoTrade: store.ManualDemoTrade,
}));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: vi.fn(async () => ({})) }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: vi.fn(async () => 'es') }));
vi.mock('@/lib/market/quote-cache', () => ({ combineAbortSignals: vi.fn(), createQuoteCache: vi.fn(() => ({ get: vi.fn(), set: vi.fn() })) }));
vi.mock('@/lib/market/cboe-chain-cache', () => ({ sharedCboeChainCache: { get: vi.fn(), set: vi.fn() } }));
vi.mock('@/lib/market/quote-freshness', () => ({ mapBackendYahooQuote: vi.fn(), sanitizeFinnhubQuote: vi.fn() }));
vi.mock('@/lib/market/cboe-options', () => ({ cboeContractKey: vi.fn(() => 'cboe-key') }));

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { convertManualDemoCurrency, getManualDemoAccount, placeManualOrder, registerManualDemoSplit } from '@/lib/actions/manual-demo.actions';

const T1 = Date.UTC(2026, 0, 10, 10);
const T2 = Date.UTC(2026, 0, 11, 10);
const T3 = Date.UTC(2026, 0, 12, 10);
const BUY_SAN = {
    clientOrderId: 'ord-0001', side: 'buy', quantity: 10, price: 50, currency: 'EUR', fee: 0,
    executedAt: T1, instrument: { kind: 'accion', symbol: 'SAN', name: 'Santander' },
};
const CONTRACT = { underlying: 'AAPL', callPut: 'call' as const, strike: 200, expiry: '2026-12-18', multiplier: 100, deliverable: 'acciones' as const, adjusted: false };

beforeEach(() => {
    store.state.trades.length = 0;
    store.state.accounts.clear();
    store.state.seq = 0;
    vi.mocked(requireAuthenticatedUser).mockReset().mockResolvedValue({ id: 'u1' } as never);
});

describe('auth y validación de entrada', () => {
    it('sin sesión no se lee ni se escribe nada', async () => {
        vi.mocked(requireAuthenticatedUser).mockRejectedValueOnce(Object.assign(new Error('no auth'), { name: 'AuthenticationError' }));
        const r = await placeManualOrder(BUY_SAN);
        expect(r).toMatchObject({ ok: false, message: 'Inicia sesión para usar la cuenta demo.' });
        expect(store.state.trades).toHaveLength(0);
        expect(store.state.accounts.size).toBe(0);
    });
    it.each([
        ['no objeto', null, 'order'],
        ['clientOrderId corto', { ...BUY_SAN, clientOrderId: 'x' }, 'clientOrderId'],
        ['side inválido', { ...BUY_SAN, side: 'hold' }, 'side'],
        ['cantidad fraccionada', { ...BUY_SAN, quantity: 1.5 }, 'quantity'],
        ['precio 0', { ...BUY_SAN, price: 0 }, 'price'],
        ['divisa GBP', { ...BUY_SAN, currency: 'GBP' }, 'currency'],
        ['fee negativa', { ...BUY_SAN, fee: -1 }, 'fee'],
        ['fecha futura', { ...BUY_SAN, executedAt: Date.now() + 86_400_000 }, 'executedAt'],
        ['símbolo vacío', { ...BUY_SAN, instrument: { kind: 'accion', symbol: ' ' } }, 'symbol'],
    ])('rechaza %s sin tocar la base de datos', async (_e, raw, field) => {
        const r = await placeManualOrder(raw);
        expect(r).toMatchObject({ ok: false, field });
        expect(store.state.trades).toHaveLength(0);
    });
});

describe('placeManualOrder: fills y rechazos contables', () => {
    it('compra feliz: descuenta el cash, crea la posición y sube la versión', async () => {
        const r = await placeManualOrder(BUY_SAN);
        expect(r).toMatchObject({ ok: true, outcome: 'filled', reason: null });
        if (!r.ok) return;
        expect(r.state.cashEUR).toBe(99_500);
        expect(r.state.positions).toEqual([expect.objectContaining({ instrumentKey: 'A:SAN', quantity: 10, avgCost: 50 })]);
        expect(store.state.accounts.get('u1')?.version).toBe(1);
        expect(store.state.trades).toHaveLength(1);
    });
    it('sobregiro: rechazo TOTAL grabado, sin fill ni cambio de estado', async () => {
        const r = await placeManualOrder({ ...BUY_SAN, quantity: 100_000 });
        expect(r).toMatchObject({ ok: true, outcome: 'rejected' });
        if (!r.ok) return;
        expect(r.reason).toContain('Saldo EUR insuficiente');
        expect(r.state.cashEUR).toBe(100_000);
        expect(r.state.positions).toEqual([]);
        const doc = store.state.trades.find((d) => d.clientOrderId === 'ord-0001');
        expect(doc).toMatchObject({ status: 'rejected', fillPrice: null, executedAt: null });
    });
    it('sobreventa sin posición: rechazo grabado', async () => {
        const r = await placeManualOrder({ ...BUY_SAN, clientOrderId: 'ord-0002', side: 'sell', quantity: 5 });
        expect(r).toMatchObject({ ok: true, outcome: 'rejected' });
        if (!r.ok) return;
        expect(r.reason).toContain('No puedes vender 5 acciones de SAN');
    });
    it('venta con posición: realiza PyG y cierra', async () => {
        await placeManualOrder(BUY_SAN);
        const r = await placeManualOrder({ ...BUY_SAN, clientOrderId: 'ord-0003', side: 'sell', quantity: 10, price: 60, executedAt: T2 });
        expect(r).toMatchObject({ ok: true, outcome: 'filled' });
        if (!r.ok) return;
        expect(r.state.cashEUR).toBe(100_100);
        expect(r.state.realizedEUR).toBe(100);
        expect(r.state.positions).toEqual([]);
    });
});

describe('idempotencia por clientOrderId', () => {
    it('mismo id y mismo payload: duplicate, sin segundo documento', async () => {
        await placeManualOrder(BUY_SAN);
        const r = await placeManualOrder(BUY_SAN);
        expect(r).toMatchObject({ ok: true, outcome: 'duplicate', reason: null });
        expect(store.state.trades).toHaveLength(1);
    });
    it('mismo id con OTRO payload: conflicto explícito, no duplicado silencioso', async () => {
        await placeManualOrder(BUY_SAN);
        const r = await placeManualOrder({ ...BUY_SAN, quantity: 20 });
        expect(r).toMatchObject({ ok: false, field: 'clientOrderId' });
        expect(store.state.trades).toHaveLength(1);
    });
    it('reintento de un rechazo: duplicate con el motivo persistido', async () => {
        await placeManualOrder({ ...BUY_SAN, quantity: 100_000 });
        const r = await placeManualOrder({ ...BUY_SAN, quantity: 100_000 });
        expect(r).toMatchObject({ ok: true, outcome: 'duplicate' });
        if (!r.ok) return;
        expect(r.reason).toContain('Saldo EUR insuficiente');
        expect(store.state.trades).toHaveLength(1);
    });
});

describe('convertManualDemoCurrency', () => {
    it('mueve cash entre divisas con el tipo introducido', async () => {
        const r = await convertManualDemoCurrency({ clientOrderId: 'fx-00001', from: 'EUR', to: 'USD', amount: 1000, rate: 1.1, executedAt: T1 });
        expect(r).toMatchObject({ ok: true, outcome: 'filled' });
        if (!r.ok) return;
        expect(r.state.cashEUR).toBe(99_000);
        expect(r.state.cashUSD).toBe(1_100);
    });
    it('sin saldo en origen: rechazo grabado', async () => {
        const r = await convertManualDemoCurrency({ clientOrderId: 'fx-00002', from: 'USD', to: 'EUR', amount: 10, rate: 0.9, executedAt: T1 });
        expect(r).toMatchObject({ ok: true, outcome: 'rejected' });
    });
    it('misma divisa origen y destino: inválido, sin tocar la base', async () => {
        const r = await convertManualDemoCurrency({ clientOrderId: 'fx-00003', from: 'EUR', to: 'EUR', amount: 10, rate: 1, executedAt: T1 });
        expect(r).toMatchObject({ ok: false, field: 'to' });
        expect(store.state.trades).toHaveLength(0);
    });
});

describe('registerManualDemoSplit', () => {
    it('split 2:1 ajusta cantidad y coste medio de la posición', async () => {
        await placeManualOrder(BUY_SAN);
        const r = await registerManualDemoSplit({ clientOrderId: 'spl-0001', symbol: 'SAN', ratioNew: 2, ratioOld: 1, executedAt: T2 });
        expect(r).toMatchObject({ ok: true, outcome: 'filled' });
        if (!r.ok) return;
        expect(r.state.positions).toEqual([expect.objectContaining({ instrumentKey: 'A:SAN', quantity: 20, avgCost: 25 })]);
        expect(r.state.cashEUR).toBe(99_500);
    });
    it('split sin posición abierta: rechazo grabado', async () => {
        const r = await registerManualDemoSplit({ clientOrderId: 'spl-0002', symbol: 'SAN', ratioNew: 2, ratioOld: 1, executedAt: T1 });
        expect(r).toMatchObject({ ok: true, outcome: 'rejected' });
    });
});

describe('opciones a través de la acción', () => {
    it('compra para abrir: prima x100 descontada y posición de opción creada', async () => {
        const r = await placeManualOrder({
            clientOrderId: 'opt-0001', side: 'buy', openClose: 'open', quantity: 1, price: 2, currency: 'EUR', fee: 0,
            executedAt: T1, instrument: { kind: 'opcion', contract: CONTRACT, name: 'AAPL 2026-12-18 200 Call' },
        });
        expect(r).toMatchObject({ ok: true, outcome: 'filled' });
        if (!r.ok) return;
        expect(r.state.cashEUR).toBe(99_800);
        expect(r.state.positions[0]).toMatchObject({ kind: 'opcion', quantity: 1, optionExpiry: '2026-12-18' });
    });
    it('venta para cerrar sin contratos: rechazo grabado', async () => {
        const r = await placeManualOrder({
            clientOrderId: 'opt-0002', side: 'sell', openClose: 'close', quantity: 1, price: 2, currency: 'EUR', fee: 0,
            executedAt: T1, instrument: { kind: 'opcion', contract: CONTRACT, name: 'AAPL 2026-12-18 200 Call' },
        });
        expect(r).toMatchObject({ ok: true, outcome: 'rejected' });
        if (!r.ok) return;
        expect(r.reason).toContain('No se pueden cerrar 1 contrato');
    });
});

describe('getManualDemoAccount', () => {
    it('crea la cuenta con el saldo inicial y los avisos de honestidad', async () => {
        const r = await getManualDemoAccount();
        expect(r.ok).toBe(true);
        if (!r.ok) return;
        expect(r.state.cashEUR).toBe(100_000);
        expect(r.state.notices.join(' ')).toContain('ficticio');
        expect(store.state.accounts.get('u1')).toBeTruthy();
    });
});
