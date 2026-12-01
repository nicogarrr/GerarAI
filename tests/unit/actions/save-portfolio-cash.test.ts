import { beforeEach, describe, expect, it, vi } from 'vitest';
const m = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn(), invalidate: vi.fn(), revalidate: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.user }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate: m.invalidate } }));
vi.mock('next/cache', () => ({ revalidatePath: m.revalidate }));
import { savePortfolioCash } from '@/lib/actions/portfolio.actions';

beforeEach(() => { Object.values(m).forEach((f) => { f.mockReset(); }); m.user.mockResolvedValue({ id: 'cash-user' }); });

describe('savePortfolioCash', () => {
    it('PUT con body exacto, retorna el saldo del backend, invalida lecturas y cuatro rutas', async () => {
        m.request.mockResolvedValue({ currency: 'USD', balance: 55.25 });
        await expect(savePortfolioCash({ currency: 'USD', balance: 55.25, asOf: '2026-11-30' })).resolves.toEqual({ ok: true, currency: 'USD', balance: 55.25 });
        expect(m.user).toHaveBeenCalledTimes(1);
        expect(m.request).toHaveBeenCalledWith('/api/portfolio/cash', { method: 'PUT', body: JSON.stringify({ currency: 'USD', balance: 55.25, as_of: '2026-11-30' }) });
        expect(m.revalidate.mock.calls.map((c) => c[0])).toEqual(['/portfolio', '/risk', '/plan', '/inicio']);
        expect(m.invalidate.mock.calls.map((c) => c[0])).toEqual(['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends', 'quality'].map((s) => `portfolio:cash-user:${s}`));
    });
    it('sin fecha manda as_of null', async () => {
        m.request.mockResolvedValue({ currency: 'EUR', balance: 0 });
        await savePortfolioCash({ currency: 'EUR', balance: 0 });
        expect(JSON.parse(m.request.mock.calls[0][1].body)).toEqual({ currency: 'EUR', balance: 0, as_of: null });
    });
    it('sin sesión no llama al backend', async () => {
        // Desde #6127 el contrato SavePortfolioCashResult también cubre la
        // sesión: error como valor, nunca una excepción para el diálogo.
        m.user.mockImplementation(() => Promise.reject(new Error('no session')));
        await expect(savePortfolioCash({ currency: 'EUR', balance: 1 })).resolves.toEqual({ ok: false, message: 'no session' });
        expect(m.request).not.toHaveBeenCalled();
        expect(m.invalidate).not.toHaveBeenCalled();
        expect(m.revalidate).not.toHaveBeenCalled();
    });
    it.each([NaN, Infinity, -Infinity])('rechaza saldo no finito %s sin llamar', async (balance) => {
        await expect(savePortfolioCash({ currency: 'EUR', balance })).resolves.toEqual({ ok: false, message: 'El saldo debe ser un número.' });
        expect(m.request).not.toHaveBeenCalled(); expect(m.invalidate).not.toHaveBeenCalled(); expect(m.revalidate).not.toHaveBeenCalled();
    });
    it.each([new Error('rechazo backend'), new Error(''), null])('error de backend retorna mensaje honesto (%s)', async (failure) => {
        m.request.mockImplementation(() => Promise.reject(failure));
        await expect(savePortfolioCash({ currency: 'EUR', balance: 10 })).resolves.toEqual({ ok: false, message: failure?.message || 'No se pudo guardar el saldo de caja.' });
        expect(m.invalidate).not.toHaveBeenCalled(); expect(m.revalidate).not.toHaveBeenCalled();
    });
});
