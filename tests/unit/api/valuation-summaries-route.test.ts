import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handler GET de los resúmenes de valoración de las tarjetas de
// cartera/watchlist/descubrir, que era una server action de cliente (EN
// SERIE en prod, medido 8-dic-2026: POST residual con la lista de símbolos
// en /portfolio). Mismo contrato que app/api/home/*: 401 sin sesión,
// {data, error} con clave genérica, Cache-Control no-store y Server-Timing.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getValuationSummaries: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/valuation-summary.actions', () => ({ getValuationSummaries: h.getValuationSummaries }));

import { GET } from '@/app/api/valuation-summaries/route';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new Request(`http://localhost${url}`);

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/valuation-summaries', () => {
    it('sin sesión responde 401 y no llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await GET(req('/api/valuation-summaries?symbols=KO'));
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getValuationSummaries).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con los resúmenes y Server-Timing', async () => {
        const items = { KO: { ticker: 'KO' }, AMZN: { ticker: 'AMZN' } };
        h.getValuationSummaries.mockResolvedValue(items);
        const res = await GET(req('/api/valuation-summaries?symbols=KO%2CAMZN'));
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
        expect(await res.json()).toEqual({ data: items, error: null });
        expect(h.getValuationSummaries).toHaveBeenCalledWith(['KO', 'AMZN']);
    });

    it('sin symbols: lista vacía a la lectura y {data:{}} honesto', async () => {
        h.getValuationSummaries.mockResolvedValue({});
        const res = await GET(req('/api/valuation-summaries'));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ data: {}, error: null });
        expect(h.getValuationSummaries).toHaveBeenCalledWith(['']);
    });

    it('lectura caída: fallback {} con clave genérica, nunca el error crudo', async () => {
        h.getValuationSummaries.mockRejectedValue(new Error('backend postgres://interno caído'));
        const res = await GET(req('/api/valuation-summaries?symbols=KO'));
        const body = await res.json();
        expect(res.status).toBe(200);
        expect(body.data).toEqual({});
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('postgres');
    });
});
