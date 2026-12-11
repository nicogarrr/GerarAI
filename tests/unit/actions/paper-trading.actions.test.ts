import { beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));
import { closePaperProposal, getCompanyPaperTrades, getPaperTrading } from '@/lib/actions/paper-trading.actions';
import { AppError } from '@/lib/types/errors';

describe('Company paper trades action', () => {
    beforeEach(() => { mocks.request.mockReset(); });
    it('asks the backend only for this ticker, encoded', async () => {
        mocks.request.mockResolvedValue([{ id: 1, ticker: 'BRK.B' }]);
        expect(await getCompanyPaperTrades('BRK.B')).toEqual({ trades: [{ id: 1, ticker: 'BRK.B' }] });
        expect(mocks.request).toHaveBeenCalledWith('/api/paper-trading/proposals?ticker=BRK.B&limit=20');
        await getCompanyPaperTrades('A&B');
        expect(mocks.request).toHaveBeenLastCalledWith('/api/paper-trading/proposals?ticker=A%26B&limit=20');
    });
    it('reports a provider failure as an error, never as an empty book', async () => {
        mocks.request.mockRejectedValue(new AppError('caído', 'RESEARCH_API_ERROR', 502));
        expect(await getCompanyPaperTrades('TEST')).toEqual({ trades: [], error: 'No se pudieron cargar las operaciones simuladas.' });
    });
    it('does not hide an authentication failure', async () => {
        mocks.request.mockRejectedValue(new AppError('sin sesión', 'UNAUTHORIZED', 401));
        await expect(getCompanyPaperTrades('TEST')).rejects.toThrow('sin sesión');
    });
    it('tampoco esconde un 403: acceso denegado se relanza, nunca se pinta como fallo de datos', async () => {
        mocks.request.mockRejectedValue(new AppError('prohibido', 'FORBIDDEN', 403));
        await expect(getCompanyPaperTrades('TEST')).rejects.toThrow('prohibido');
    });
});

describe('Paper trading actions con AppError serializado (sin statusCode)', () => {
    beforeEach(() => { mocks.request.mockReset(); });
    // Un AppError que cruza la frontera de una server action puede llegar sin statusCode:
    // no es un 401/403 y nunca debe confundirse con un fallo de autenticación.
    it('la ficha declara el error visible, no lo trata como auth ni lo esconde', async () => {
        const error = new AppError('caído', 'RESEARCH_API_ERROR', 502);
        Object.defineProperty(error, 'statusCode', { value: undefined });
        mocks.request.mockRejectedValue(error);
        expect(await getCompanyPaperTrades('TEST')).toEqual({ trades: [], error: 'No se pudieron cargar las operaciones simuladas.' });
    });
    it('la cartera declara su estado de error con el statusCode perdido en tránsito', async () => {
        const error = new AppError('boom', 'EXTERNAL_API_ERROR', 500);
        Object.defineProperty(error, 'statusCode', { value: undefined });
        mocks.request.mockRejectedValue(error);
        expect(await getPaperTrading()).toEqual({ trades: [], score: { groups: [] }, error: 'No se pudo cargar la cartera simulada.' });
    });
});
    it('la cartera relanza un 403: no se declara "error de carga" lo que es acceso denegado', async () => {
        mocks.request.mockRejectedValue(new AppError('prohibido', 'RESEARCH_API_ERROR', 403));
        await expect(getPaperTrading()).rejects.toThrow('prohibido');
    });


describe('manual simulation close', () => {
    beforeEach(() => mocks.request.mockReset());
    it.each([0, -1, 1.1, Infinity, NaN])('does not request invalid ID %s', async (id) => {
        expect(await closePaperProposal(id)).toEqual({ success: false, reason: 'unknown' });
        expect(mocks.request).not.toHaveBeenCalled();
    });
    it.each([
        ['Sin precio real reciente para cerrar', 'price_unavailable'],
        ['No recent real price to close', 'price_unavailable'],
        ['Falta una cotización posterior a la entrada', 'quote_not_after_entry'],
        ['Missing a quote after the entry', 'quote_not_after_entry'],
        ['otra causa', 'unknown'],
    ])('maps API 409 detail %s independently of the backend locale flag', async (detail, reason) => {
        mocks.request.mockRejectedValueOnce(new AppError(detail, 'RESEARCH_API_ERROR', 409));
        expect(await closePaperProposal(42)).toEqual({ success: false, reason });
    });
    it('posts a valid ID to the simulated close endpoint', async () => {
        const trade = { id: 42, status: 'closed' };
        mocks.request.mockResolvedValueOnce(trade);
        expect(await closePaperProposal(42)).toEqual({ success: true, trade });
        expect(mocks.request).toHaveBeenCalledExactlyOnceWith('/api/paper-trading/proposals/42/close', { method: 'POST' });
    });
});
