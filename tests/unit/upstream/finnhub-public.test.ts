import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const loadModule = async (apiKey?: string) => {
  vi.resetModules();
  if (apiKey === undefined) delete process.env.FINNHUB_API_KEY;
  else process.env.FINNHUB_API_KEY = apiKey;
  return import('@/lib/upstream/finnhub-public');
};

const jsonResponse = (data: unknown, status = 200) =>
  ({
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 429 ? 'Too Many Requests' : 'OK',
    headers: { get: () => 'application/json' },
    json: async () => data,
  }) as unknown as Response;

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn());
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
  delete process.env.FINNHUB_API_KEY;
});

describe('finnhub-public', () => {
  it('search devuelve los resultados de Finnhub con host fijo del entorno', async () => {
    const { searchPublicFinnhub } = await loadModule('key');
    (fetch as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse({ result: [{ symbol: 'AAPL', description: 'Apple Inc', type: 'Common Stock' }] }),
    );
    const results = await searchPublicFinnhub('AAPL');
    expect(results).toEqual([{ symbol: 'AAPL', description: 'Apple Inc', type: 'Common Stock' }]);
    const url = String((fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]?.[0]);
    expect(url.startsWith('https://finnhub.io/api/v1/search')).toBe(true);
    expect(url).toContain('q=AAPL');
  });

  it('sin clave Finnhub no hay proveedor público', async () => {
    const { searchPublicFinnhub } = await loadModule(undefined);
    // Se aserta por nombre/código y no por identidad de clase: loadModule hace
    // resetModules y reimporta lib/types/errors, así que instanceof fallaría aunque el error sea correcto.
    await expect(searchPublicFinnhub('AAPL')).rejects.toMatchObject({
      name: 'ExternalAPIError',
      code: 'EXTERNAL_API_ERROR',
    });
    expect(fetch).not.toHaveBeenCalled();
  });

  it('429 de Finnhub es RateLimitError, no un vacío silencioso', async () => {
    const { searchPublicFinnhub } = await loadModule('key');
    (fetch as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(jsonResponse({}, 429));
    await expect(searchPublicFinnhub('AAPL')).rejects.toMatchObject({
      name: 'RateLimitError',
      code: 'RATE_LIMIT_ERROR',
    });
  });

  it('quote sin precio válido es null, no un cero inventado', async () => {
    const { fetchPublicFinnhubQuote } = await loadModule('key');
    (fetch as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(jsonResponse({ c: 0, d: 0, dp: 0 }));
    expect(await fetchPublicFinnhubQuote('XXXX')).toBeNull();
  });
});
