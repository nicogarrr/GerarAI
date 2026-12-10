import { beforeEach, describe, expect, it, vi } from 'vitest';

const auth = vi.fn();
const getChain = vi.fn();
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: () => auth() }));
vi.mock('@/lib/market/cboe-chain-cache', () => ({
    sharedCboeChainCache: { getChain: (...args: unknown[]) => getChain(...args) },
}));

import { getDemoOptionChain } from '@/lib/actions/demo-option-chain.actions';

type Premium = { lastTradePrice: number | null; lastTradeTime: string | null };

function attempt(chain: Map<string, Premium> | null, extra: Record<string, unknown> = {}) {
    return {
        chain,
        fetchFailed: false,
        retryAfterSeconds: null,
        fetchedAt: chain ? 1_700_000_000_000 : null,
        saturated: false,
        ...extra,
    };
}

function chainOf(entries: Array<[string, Premium]>): Map<string, Premium> {
    return new Map(entries);
}

beforeEach(() => {
    auth.mockReset().mockResolvedValue({ id: 'user' });
    getChain.mockReset();
});

describe('getDemoOptionChain', () => {
    it('auth primero: sin sesión no toca la fuente', async () => {
        auth.mockRejectedValue(new Error('no session'));
        expect(await getDemoOptionChain('AAPL')).toEqual({ ok: false, reason: 'noAuth' });
        expect(getChain).not.toHaveBeenCalled();
    });

    it.each([
        ['no string', 123],
        ['vacío', ''],
        ['solo espacios', '   '],
        ['empieza por dígito', '1ABC'],
        ['caracteres no OCC', 'A B'],
        ['demasiado largo', 'ABCDEFGHIJK'],
    ])('símbolo inválido (%s) se rechaza sin consultar la fuente', async (_label, symbol) => {
        expect(await getDemoOptionChain(symbol)).toEqual({ ok: false, reason: 'invalidSymbol' });
        expect(getChain).not.toHaveBeenCalled();
    });

    it('normaliza el subyacente a mayúsculas antes de consultar', async () => {
        getChain.mockResolvedValue(attempt(chainOf([['BRK.B|2026-01-16|call|400000', { lastTradePrice: 3.4, lastTradeTime: '10:00:00' }]])));
        const result = await getDemoOptionChain(' brk.b ');
        expect(getChain).toHaveBeenCalledWith('BRK.B');
        expect(result).toMatchObject({ ok: true, underlying: 'BRK.B' });
    });

    it('saturación local de la caché se devuelve como saturated', async () => {
        getChain.mockResolvedValue(attempt(null, { saturated: true }));
        expect(await getDemoOptionChain('AAPL')).toEqual({ ok: false, reason: 'saturated' });
    });

    it.each([
        ['fetch fallido', attempt(null, { fetchFailed: true })],
        ['cadena ausente', attempt(null, { fetchedAt: 1_700_000_000_000 })],
        ['cadena sin fetchedAt', attempt(chainOf([['AAPL|2026-01-16|call|150000', { lastTradePrice: 1, lastTradeTime: '10:00:00' }]]), { fetchedAt: null })],
    ])('fuente no disponible (%s) es sourceUnavailable', async (_label, value) => {
        getChain.mockResolvedValue(value);
        expect(await getDemoOptionChain('AAPL')).toEqual({ ok: false, reason: 'sourceUnavailable' });
    });

    it('agrupa por vencimiento, ordena y distingue lado ausente de listado sin operación', async () => {
        getChain.mockResolvedValue(attempt(chainOf([
            ['AAPL|2026-02-20|call|150000', { lastTradePrice: 2.5, lastTradeTime: '10:15:00' }],
            ['AAPL|2026-01-16|put|150000', { lastTradePrice: 1.1, lastTradeTime: null }],
            ['AAPL|2026-01-16|call|150000', { lastTradePrice: 1.9, lastTradeTime: '09:45:00' }],
            ['AAPL|2026-01-16|call|155000', { lastTradePrice: null, lastTradeTime: '09:46:00' }],
        ])));
        const result = await getDemoOptionChain('AAPL');
        expect(result).toEqual({
            ok: true,
            underlying: 'AAPL',
            fetchedAt: 1_700_000_000_000,
            expiries: [
                {
                    expiry: '2026-01-16',
                    strikes: [
                        { strike: 150, put: null, call: { price: 1.9, time: '09:45:00' } },
                        { strike: 155, call: null },
                    ],
                },
                { expiry: '2026-02-20', strikes: [{ strike: 150, call: { price: 2.5, time: '10:15:00' } }] },
            ],
        });
    });

    it('descarta entradas malformadas de la fuente y conserva las válidas', async () => {
        getChain.mockResolvedValue(attempt(chainOf([
            ['AAPL|2026-01-16|call', { lastTradePrice: 1, lastTradeTime: '10:00:00' }],
            ['AAPL|2026-01-16|mid|150000', { lastTradePrice: 1, lastTradeTime: '10:00:00' }],
            ['AAPL|2026-01-16|call|abc', { lastTradePrice: 1, lastTradeTime: '10:00:00' }],
            ['AAPL|2026-01-16|call|150000', { lastTradePrice: 1.05, lastTradeTime: '10:00:00' }],
        ])));
        const result = await getDemoOptionChain('AAPL');
        expect(result).toEqual({
            ok: true,
            underlying: 'AAPL',
            fetchedAt: 1_700_000_000_000,
            expiries: [{ expiry: '2026-01-16', strikes: [{ strike: 150, call: { price: 1.05, time: '10:00:00' } }] }],
        });
    });

    it('acota el selector a los 8 vencimientos más próximos', async () => {
        const entries: Array<[string, Premium]> = [];
        for (let month = 1; month <= 9; month += 1) {
            entries.push([`AAPL|2026-${String(month).padStart(2, '0')}-16|call|150000`, { lastTradePrice: 1, lastTradeTime: '10:00:00' }]);
        }
        getChain.mockResolvedValue(attempt(chainOf(entries)));
        const result = await getDemoOptionChain('AAPL');
        expect(result.ok).toBe(true);
        if (result.ok) {
            expect(result.expiries).toHaveLength(8);
            expect(result.expiries.map((expiry) => expiry.expiry)).toEqual([
                '2026-01-16', '2026-02-16', '2026-03-16', '2026-04-16',
                '2026-05-16', '2026-06-16', '2026-07-16', '2026-08-16',
            ]);
        }
    });

    it('cadena vacía es notCovered', async () => {
        getChain.mockResolvedValue(attempt(chainOf([])));
        expect(await getDemoOptionChain('AAPL')).toEqual({ ok: false, reason: 'notCovered' });
    });

    it('cadena con solo entradas malformadas es notCovered', async () => {
        getChain.mockResolvedValue(attempt(chainOf([
            ['AAPL|2026-01-16|put', { lastTradePrice: 1, lastTradeTime: '10:00:00' }],
            ['AAPL|2026-01-16|mid|150000', { lastTradePrice: 1, lastTradeTime: '10:00:00' }],
        ])));
        expect(await getDemoOptionChain('AAPL')).toEqual({ ok: false, reason: 'notCovered' });
    });
});
