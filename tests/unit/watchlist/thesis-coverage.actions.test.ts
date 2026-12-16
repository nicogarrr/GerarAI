import { beforeEach, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: h.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.user }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: async () => 'es' }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));

import { getWatchlistThesisCoverage } from '@/lib/actions/watchlist.actions';

beforeEach(() => {
    h.request.mockReset();
    h.user.mockReset().mockResolvedValue({ id: 'u1' });
});

it('pide la cobertura al backend y la devuelve tal cual', async () => {
    const payload = { followed: 4, paused: 1, evaluated: 3, covered: 2, generating: 1, insufficient_data: 0, pending: 0, coverage_pct: 66.7 };
    h.request.mockResolvedValue(payload);
    const out = await getWatchlistThesisCoverage();
    expect(h.request).toHaveBeenCalledWith('/api/watchlist/thesis-coverage');
    expect(out).toEqual({ coverage: payload, unavailable: false });
});

it('distingue backend caido o respuesta invalida de cobertura vacia', async () => {
    h.request.mockRejectedValueOnce(new Error('down'));
    expect(await getWatchlistThesisCoverage()).toEqual({ coverage: null, unavailable: true });
    h.request.mockResolvedValueOnce(null);
    expect(await getWatchlistThesisCoverage()).toEqual({ coverage: null, unavailable: true });
    h.request.mockResolvedValueOnce({ followed: 0 });
    expect((await getWatchlistThesisCoverage()).unavailable).toBe(true);
});

const complete = {
    followed: 4, paused: 1, evaluated: 3, covered: 2, generating: 1, insufficient_data: 0, pending: 0, coverage_pct: 66.7,
};

it.each([
    { coverage_pct: Number.NaN }, { coverage_pct: 166.7 }, { coverage_pct: 99.9 },
    { covered: 2.5 }, { covered: 4 }, { paused: -1 }, { paused: 0 },
    { evaluated: undefined }, { pending: 1 }, { generating: '1' },
])('no publica una cobertura incoherente: %j', async (over) => {
    h.request.mockResolvedValue({ ...complete, ...over });
    expect(await getWatchlistThesisCoverage()).toEqual({ coverage: null, unavailable: true });
});

it.each([
    { ...complete, followed: 16, paused: 0, evaluated: 16, covered: 1, generating: 0, pending: 15, coverage_pct: 6.2 },
    { ...complete, followed: 1, paused: 1, evaluated: 0, covered: 0, generating: 0, coverage_pct: 0 },
])('respeta el redondeo del motor y las pausas: %j', async (payload) => {
    h.request.mockResolvedValue(payload);
    expect(await getWatchlistThesisCoverage()).toEqual({ coverage: payload, unavailable: false });
});
