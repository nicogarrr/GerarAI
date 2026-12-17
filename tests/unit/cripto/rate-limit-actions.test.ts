import { beforeEach, expect, it, vi } from 'vitest';
const request = vi.hoisted(() => vi.fn());
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));
import { getCriptoInforme, getCriptoMarket, getCriptoSenales, getCriptoSentiment } from '@/lib/actions/cripto.actions';

beforeEach(() => request.mockReset().mockResolvedValue({}));

it.each([
    [getCriptoSentiment, '/api/cripto/sentimiento'],
    [getCriptoMarket, '/api/cripto/mercado'],
    [getCriptoSenales, '/api/cripto/senales'],
    [getCriptoInforme, '/api/cripto/informe'],
] as const)('passes the finite deadline without automatic timeout or HTTP retries for %s', async (get, path) => {
    await get();
    expect(request).toHaveBeenCalledExactlyOnceWith(path, { timeoutMs: 8_000, retryOnTimeout: false, retryOnRateLimit: false });
});
