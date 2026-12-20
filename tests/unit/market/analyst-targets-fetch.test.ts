import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  ANALYST_TARGETS_BATCH_TIMEOUT_MS,
  fetchListingAnalystTargetsBatch,
} from '@/lib/market/analyst-targets-fetch';

/**
 * Auditoría 7, hallazgo 6: sin timeout, un backend colgado dejaba la
 * columna «OBJ. ANALISTAS» en «Cargando…» para siempre. Con timeout, el
 * lote rechaza con `analyst_targets_timeout` y la línea resuelve a N/D.
 */
describe('fetchListingAnalystTargetsBatch · timeout (auditoría 7, hallazgo 6)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('rechaza tras el timeout si el backend no responde', async () => {
    // 8 s desde el ajuste móvil 14-dic (15-16 s se leía como «cargando eterno»).
    expect(ANALYST_TARGETS_BATCH_TIMEOUT_MS).toBe(8_000);
    vi.useFakeTimers();
    // Fetch que se queda colgado pero respeta la señal de aborto.
    const hangingFetch = vi.fn(
      (_url: string, init?: { signal?: AbortSignal }) =>
        new Promise<never>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
        }),
    );
    vi.stubGlobal('fetch', hangingFetch);
    const pending = fetchListingAnalystTargetsBatch([{ symbol: 'NVDA' }]);
    const assertion = expect(pending).rejects.toThrow('analyst_targets_timeout');
    await vi.advanceTimersByTimeAsync(ANALYST_TARGETS_BATCH_TIMEOUT_MS);
    await assertion;
    expect(hangingFetch).toHaveBeenCalledOnce();
  });

  it('distingue sin listado verificado (null) de resolver en servidor (omitido)', async () => {
    // Colapsar ambos a «SYM:» retenía el lote tras el basics agregado
    // y empujaba las filas con consenso al aborto de 8 s (N/D en serie).
    const fetchMock = vi.fn(async (_url: string) => ({
      ok: true,
      json: async () => ({ data: {}, error: null }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    await fetchListingAnalystTargetsBatch([
      { symbol: 'NESN', quoteSymbol: null },
      { symbol: 'AAPL' },
      { symbol: 'ITX', quoteSymbol: 'ITX.MC' },
    ]);
    const url = decodeURIComponent(fetchMock.mock.calls[0][0]);
    expect(url).toContain('items=NESN:-,AAPL:,ITX:ITX.MC');
  });

  it('devuelve los datos si el backend responde antes del timeout', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: true,
        json: async () => ({ data: { 'NVDA:': { status: 'available', mean: 245.24 } }, error: null }),
      })),
    );
    await expect(fetchListingAnalystTargetsBatch([{ symbol: 'NVDA' }])).resolves.toEqual({
      'NVDA:': { status: 'available', mean: 245.24 },
    });
  });
});
