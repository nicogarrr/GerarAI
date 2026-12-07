import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers GET de las lecturas de montaje de las LISTAS (/portfolio y
// /watchlist): cotización extendida y consenso de analistas por lote. Eran
// server actions de cliente EN SERIE (medido en prod, 7-dic-2026: /portfolio
// 2 POSTs seguidos de 0,4 s y 3,4 s; /watchlist 3 POSTs de 1,7 s, 2,5 s y
// 2,6 s — cada uno arrancaba al acabar el anterior). Mismo contrato que
// app/api/home/*: 401 antes de validar, {data, error} con clave genérica,
// no-store y Server-Timing.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getExtendedQuotes: vi.fn(),
    getListingAnalystTargetsBatch: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getExtendedQuotes: h.getExtendedQuotes }));
vi.mock('@/lib/actions/analyst-targets.actions', () => ({ getListingAnalystTargetsBatch: h.getListingAnalystTargetsBatch }));

import { GET as extendedQuotesGET } from '@/app/api/market/extended-quotes/route';
import { GET as analystTargetsGET } from '@/app/api/market/analyst-targets/route';
import { NextRequest } from 'next/server';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new NextRequest(`http://localhost${url}`);

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/market/extended-quotes', () => {
    it('sin sesión responde 401 y no llama al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await extendedQuotesGET(req('/api/market/extended-quotes?symbols=KO'));
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getExtendedQuotes).not.toHaveBeenCalled();
    });

    it('parsea symbols (trim, mayúsculas, dedupe) y devuelve {data, error:null}', async () => {
        const quotes = { KO: { price: 61.2, price_session: 'post' }, PEP: null };
        h.getExtendedQuotes.mockResolvedValue(quotes);
        const res = await extendedQuotesGET(req('/api/market/extended-quotes?symbols=ko,%20PEP,KO'));
        expect(res.status).toBe(200);
        expect(h.getExtendedQuotes).toHaveBeenCalledWith(['KO', 'PEP']);
        expect(await res.json()).toEqual({ data: quotes, error: null });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
    });

    it('acota la lista a 100 símbolos (mismo tope que la action)', async () => {
        h.getExtendedQuotes.mockResolvedValue({});
        const many = Array.from({ length: 120 }, (_, i) => `S${i}`).join(',');
        await extendedQuotesGET(req(`/api/market/extended-quotes?symbols=${many}`));
        expect(h.getExtendedQuotes).toHaveBeenCalledWith(Array.from({ length: 100 }, (_, i) => `S${i}`));
    });

    it('lectura caída: mapa vacío con clave genérica, nunca el error crudo', async () => {
        h.getExtendedQuotes.mockRejectedValue(new Error('Yahoo 502 upstream'));
        const res = await extendedQuotesGET(req('/api/market/extended-quotes?symbols=KO'));
        const body = await res.json();
        expect(body.data).toEqual({});
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('Yahoo');
    });
});

describe('GET /api/market/analyst-targets', () => {
    it('sin sesión responde 401 y no llama al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await analystTargetsGET(req('/api/market/analyst-targets?items=KO:'));
        expect(res.status).toBe(401);
        expect(h.getListingAnalystTargetsBatch).not.toHaveBeenCalled();
    });

    it('parsea items SYM:QUOTE (quoteSymbol vacío = undefined, dedupe, orden)', async () => {
        const targets = { 'KO:': { status: 'available', mean: 70 } };
        h.getListingAnalystTargetsBatch.mockResolvedValue(targets);
        const res = await analystTargetsGET(req('/api/market/analyst-targets?items=ko:,cgeo.l:cgeo.l,KO:'));
        expect(res.status).toBe(200);
        expect(h.getListingAnalystTargetsBatch).toHaveBeenCalledWith([
            { symbol: 'KO', quoteSymbol: undefined },
            { symbol: 'CGEO.L', quoteSymbol: 'CGEO.L' },
        ]);
        expect(await res.json()).toEqual({ data: targets, error: null });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('acota la lista a 100 items (mismo tope que la action)', async () => {
        h.getListingAnalystTargetsBatch.mockResolvedValue({});
        const many = Array.from({ length: 120 }, (_, i) => `S${i}:`).join(',');
        await analystTargetsGET(req(`/api/market/analyst-targets?items=${many}`));
        expect(h.getListingAnalystTargetsBatch.mock.calls[0][0]).toHaveLength(100);
    });

    it('lectura caída: mapa vacío con clave genérica, nunca el error crudo', async () => {
        h.getListingAnalystTargetsBatch.mockRejectedValue(new Error('Yahoo 502 upstream'));
        const res = await analystTargetsGET(req('/api/market/analyst-targets?items=KO:'));
        const body = await res.json();
        expect(body.data).toEqual({});
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('Yahoo');
    });
});
