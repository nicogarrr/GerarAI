import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => vi.fn());
const request = vi.hoisted(() => vi.fn());
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: auth }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));
import { getOfficialMacroForHorizon } from '@/lib/actions/official-macro.actions';

beforeEach(() => { auth.mockReset(); request.mockReset(); });
afterEach(() => vi.unstubAllEnvs());

describe('horizon macro reads', () => {
    it('does not authenticate or call providers when disabled or ineligible', async () => {
        vi.stubEnv('FREE_SOURCES_ENABLED', '0');
        vi.stubEnv('FREE_SOURCES_ECB_MRO_ENABLED', '1');
        expect(await getOfficialMacroForHorizon('largo')).toEqual([]);
        vi.stubEnv('FREE_SOURCES_ENABLED', '1');
        expect(await getOfficialMacroForHorizon('intradia')).toEqual([]);
        expect(auth).not.toHaveBeenCalled();
        expect(request).not.toHaveBeenCalled();
    });
    it('rechecks the actual user horizon, not a caller-selected bypass', async () => {
        vi.stubEnv('FREE_SOURCES_ENABLED', '1');
        vi.stubEnv('FREE_SOURCES_ECB_MRO_ENABLED', '1');
        auth.mockResolvedValue({ tradingHorizon: 'intradia' });
        expect(await getOfficialMacroForHorizon('largo')).toEqual([]);
        expect(request).not.toHaveBeenCalled();
    });
    it('reads only the enabled subset and isolates a failed call from a successful one', async () => {
        vi.stubEnv('FREE_SOURCES_ENABLED', '1');
        vi.stubEnv('FREE_SOURCES_ECB_MRO_ENABLED', '1');
        vi.stubEnv('FREE_SOURCES_EUROSTAT_UNEMPLOYMENT_ENABLED', '1');
        auth.mockResolvedValue({ tradingHorizon: 'largo' });
        request.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ indicators: [{
            id: 'paro_espana', fuente: 'Eurostat', dataset: 'une_rt_m', geo: 'ES', periodo: '2020-01', valor: 10, estado: 'ok',
        }] });
        const results = await getOfficialMacroForHorizon('largo');
        expect(request.mock.calls.map(([path]) => path)).toEqual([
            '/api/macro-calendar/ecb?subset=mro', '/api/macro-calendar/eurostat?subset=unemployment',
        ]);
        expect(request.mock.calls.every(([, opts]) => opts.retryOnRateLimit === false && opts.retryOnTimeout === false)).toBe(true);
        expect(results[0].items[0].value).toBeNull();
        expect(results[1].items[1].value).toBe(10);
    });
});
