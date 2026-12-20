import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

process.env.RESEARCH_AUTH_SECRET =
  process.env.RESEARCH_AUTH_SECRET || 'test-secret-de-32-caracteres-minimo!!';

vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: async () => ({
    id: 'tenant-coalesce',
    email: 'user@example.dev',
    username: 'inversor_demo',
  }),
}));

import { researchRequest } from '@/lib/research/client';

describe('researchRequest GET coalescing with username signature', () => {
  beforeEach(() => {
    vi.spyOn(console, 'info').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('coalesces concurrent identical GETs even with distinct nonce and username signature', async () => {
    let resolveFetch!: (res: Response) => void;
    const fetchSpy = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    );
    vi.stubGlobal('fetch', fetchSpy);

    const p1 = researchRequest<{ value: number }>('/api/companies/AAPL/ttm', {
      headers: {
        'X-CavaAI-Nonce': 'nonce-1',
        'X-CavaAI-Username-Signature': 'sig-user-1',
      },
    });
    const p2 = researchRequest<{ value: number }>('/api/companies/AAPL/ttm', {
      headers: {
        'X-CavaAI-Nonce': 'nonce-2',
        'X-CavaAI-Username-Signature': 'sig-user-2',
      },
    });

    // Wait a tick for both async header builders to enter pendingReads.
    await new Promise((r) => setTimeout(r, 10));
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    resolveFetch(
      new Response(JSON.stringify({ value: 42 }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );

    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1).toEqual({ value: 42 });
    expect(r2).toEqual({ value: 42 });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});
