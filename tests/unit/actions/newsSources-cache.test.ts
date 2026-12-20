import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
  getFinnhubNewsCandidates: vi.fn(async () => [] as unknown[]),
}));

vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: mocks.requireAuthenticatedUser,
}));
vi.mock('@/lib/news/finnhub-only-news', () => ({
  getFinnhubNewsCandidates: mocks.getFinnhubNewsCandidates,
}));

import { getNewsWithFallback } from '@/lib/actions/newsSources.actions';
import { requestCache } from '@/lib/cache/requestCache';

describe('getNewsWithFallback caching', () => {
  beforeEach(() => {
    requestCache.clear();
    mocks.getFinnhubNewsCandidates.mockReset();
  });

  afterEach(() => {
    requestCache.clear();
  });

  it('caches non-empty aggregated news across normalized symbol lists', async () => {
    mocks.getFinnhubNewsCandidates.mockResolvedValue([
      {
        id: 'fh-1',
        headline: 'Apple stock gains after quarterly earnings beat',
        summary: 'Revenue rose across services and hardware segments.',
        source: 'Reuters',
        url: 'https://news.example/aapl-cache-1',
        image: '',
        datetime: 1_700_000_000,
        related: 'AAPL',
        category: 'company',
      },
    ]);

    const first = await getNewsWithFallback(['MSFT', ' aapl '], 6);
    const second = await getNewsWithFallback(['AAPL', 'msft'], 6);

    expect(first).toHaveLength(1);
    expect(second).toEqual(first);
    expect(mocks.getFinnhubNewsCandidates).toHaveBeenCalledTimes(1);
  });

  it('does not cache empty results so a subsequent recovery succeeds', async () => {
    mocks.getFinnhubNewsCandidates
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        {
          id: 'fh-2',
          headline: 'Microsoft cloud revenue accelerates this quarter',
          summary: 'Quarterly earnings surpassed consensus estimates.',
          source: 'Reuters',
          url: 'https://news.example/msft-recovery',
          image: '',
          datetime: 1_700_000_100,
          related: 'MSFT',
          category: 'company',
        },
      ]);

    expect(await getNewsWithFallback(['MSFT'], 6)).toEqual([]);
    const recovered = await getNewsWithFallback(['MSFT'], 6);
    expect(recovered).toHaveLength(1);
    expect(mocks.getFinnhubNewsCandidates).toHaveBeenCalledTimes(2);
  });
});
