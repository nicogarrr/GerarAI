import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser } = vi.hoisted(() => ({
    researchRequest: vi.fn<(...args: any[]) => any>(async () => ({})),
    requireAuthenticatedUser: vi.fn<(...args: any[]) => any>(async () => ({ id: 'user-1' })),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));

import { getDividendCalendar } from '@/lib/actions/catalysts.actions';

describe('getDividendCalendar', () => {
    beforeEach(() => {
        researchRequest.mockClear();
        requireAuthenticatedUser.mockClear();
    });

    it('sin rango llama a /api/calendar/dividends sin query, tras autenticar', async () => {
        await getDividendCalendar();
        expect(requireAuthenticatedUser).toHaveBeenCalledTimes(1);
        expect(researchRequest).toHaveBeenCalledWith('/api/calendar/dividends');
    });

    it('un rango ISO válido viaja como query string', async () => {
        await getDividendCalendar({ desde: '2026-12-01', hasta: '2026-12-07' });
        expect(researchRequest).toHaveBeenCalledWith('/api/calendar/dividends?desde=2026-12-01&hasta=2026-12-07');
    });

    it.each([
        ['2026-2-3', '2026-12-07', '/api/calendar/dividends?hasta=2026-12-07'],
        ['2026-12-01', '07/12/2026', '/api/calendar/dividends?desde=2026-12-01'],
        ['no-es-fecha', 'tampoco', '/api/calendar/dividends'],
    ])('descarta el extremo que no es YYYY-MM-DD (%s, %s)', async (desde, hasta, expected) => {
        await getDividendCalendar({ desde, hasta });
        expect(researchRequest).toHaveBeenCalledWith(expected);
    });
});
