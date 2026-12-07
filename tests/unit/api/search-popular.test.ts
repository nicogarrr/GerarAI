import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handler GET de las populares del buscador (Ctrl+K). Antes era una
// server action: se ejecutaba EN SERIE tras las secciones del inicio y su
// POST sumaba a la cadena de arranque (medido en prod). Como GET corre en
// paralelo con el resto de lecturas y el calentado del gatillo no necesita
// importar finnhub.actions en diferido.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getPopularStocks: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getPopularStocks: h.getPopularStocks }));

import { GET as popularGET } from '@/app/api/search/popular/route';
import { AuthenticationError } from '@/lib/types/errors';

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/search/popular', () => {
    it('sin sesión responde 401 y no llama al proveedor', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await popularGET();
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getPopularStocks).not.toHaveBeenCalled();
    });

    it('devuelve {data:{status:ok, stocks}, error:null} con no-store', async () => {
        const stocks = [{ symbol: 'AAPL', name: 'Apple', exchange: 'US', type: 'Common Stock', isInWatchlist: false }];
        h.getPopularStocks.mockResolvedValue({ status: 'ok', stocks });
        const res = await popularGET();
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(await res.json()).toEqual({ data: { status: 'ok', stocks }, error: null });
    });

    it('el estado error de la action se propaga como data.status=error sin clave de sección', async () => {
        h.getPopularStocks.mockResolvedValue({ status: 'error' });
        const res = await popularGET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ data: { status: 'error' }, error: null });
    });

    it('lectura lanzada: fallback {status:error} con clave genérica, nunca el error crudo', async () => {
        h.getPopularStocks.mockRejectedValue(new Error('Finnhub 502 upstream'));
        const res = await popularGET();
        const body = await res.json();
        expect(body.data).toEqual({ status: 'error' });
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('Finnhub');
    });
});
