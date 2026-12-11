import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { searchPublicFinnhub, searchSecUniverse } = vi.hoisted(() => ({
  searchPublicFinnhub: vi.fn(),
  searchSecUniverse: vi.fn(),
}));
vi.mock('@/lib/upstream/finnhub-public', () => ({ searchPublicFinnhub }));
vi.mock('@/lib/market/sec-universe-search', () => ({ searchSecUniverse }));

import { searchPublicCompanies } from '@/lib/market/public-search';

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, 'error').mockImplementation(() => {});
  searchSecUniverse.mockResolvedValue([]);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('searchPublicCompanies', () => {
  it('devuelve ticker y nombre de Finnhub sin sesión', async () => {
    searchPublicFinnhub.mockResolvedValue([
      { symbol: 'AAPL', description: 'Apple Inc', displaySymbol: 'AAPL', type: 'Common Stock' },
    ]);
    const result = await searchPublicCompanies('AAPL');
    expect(result.status).toBe('ok');
    expect(result.results).toEqual([{ symbol: 'AAPL', name: 'Apple Inc', exchange: 'US' }]);
    expect(searchPublicFinnhub).toHaveBeenCalledWith('AAPL');
  });

  it('consulta no admitida es resultado vacío, no fallo del proveedor', async () => {
    expect(await searchPublicCompanies('a')).toEqual({ status: 'ok', results: [] });
    expect(await searchPublicCompanies('<script>')).toEqual({ status: 'ok', results: [] });
    expect(searchPublicFinnhub).not.toHaveBeenCalled();
  });

  it('sin nada en Finnhub usa el registro SEC como respaldo', async () => {
    searchPublicFinnhub.mockResolvedValue([]);
    searchSecUniverse.mockResolvedValue([
      { symbol: 'ANT', name: 'Anthropic, PBC', exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false },
    ]);
    const result = await searchPublicCompanies('Antrophic');
    expect(result.status).toBe('ok');
    expect(result.results[0]?.symbol).toBe('ANT');
  });

  it('proveedor caído y sin nada local es error, no resultados inventados', async () => {
    searchPublicFinnhub.mockRejectedValue(new Error('finnhub down'));
    const result = await searchPublicCompanies('AAPL');
    expect(result).toEqual({ status: 'error', results: [] });
  });
});
