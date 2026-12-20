import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { HOLDING_SIGNALS_SLOW_MS, useHoldingSignalsState } from '@/components/portfolio/HoldingSignals';

const SIGNALS = {
  fairValues: {
    UBER: {
      value: 164.69,
      currency: 'USD',
      label: 'DCF',
      source: 'motor',
      asOf: '2026-12-10',
      publishable: true,
      stale: false,
      warnings: [],
    },
  },
  dca: null,
  fairValuesFailed: false,
  dcaFailed: false,
};

describe('useHoldingSignalsState (reconciliación Inicio/Cartera)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('devuelve las señales con failed=false cuando la lectura va bien', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: true, json: async () => ({ data: SIGNALS, error: null }) }),
    );
    const { result } = renderHook(() => useHoldingSignalsState(['UBER']));
    await waitFor(() => expect(result.current.signals).not.toBeNull());
    expect(result.current.fairValuesFailed).toBe(false);
    expect(result.current.dcaFailed).toBe(false);
    expect(result.current.signals?.fairValues.UBER?.value).toBe(164.69);
  });

  it('pasado el umbral sin respuesta degrada el «…» (slow) y la respuesta tardía lo sustituye', async () => {
    vi.useFakeTimers();
    try {
      let resolveFetch!: (value: unknown) => void;
      vi.stubGlobal('fetch', vi.fn().mockImplementation(() => new Promise((resolve) => { resolveFetch = resolve; })));
      const { result } = renderHook(() => useHoldingSignalsState(['UBER']));
      expect(result.current.signals).toBeNull();
      expect(result.current.slow).toBe(false);
      await act(async () => { await vi.advanceTimersByTimeAsync(HOLDING_SIGNALS_SLOW_MS + 1); });
      expect(result.current.signals).toBeNull();
      expect(result.current.slow).toBe(true);
      resolveFetch({ ok: true, json: async () => ({ data: SIGNALS, error: null }) });
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      expect(result.current.signals).not.toBeNull();
      expect(result.current.slow).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('distingue el fallo de lectura de «no hay valor justo»: failed=true y señales vacías', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('backend down')));
    const { result } = renderHook(() => useHoldingSignalsState(['UBER', 'BN']));
    await waitFor(() => expect(result.current.signals).not.toBeNull());
    expect(result.current.fairValuesFailed).toBe(true);
    expect(result.current.dcaFailed).toBe(true);
    // Vacías pero marcadas como fallo: la UI dice «no se pudo cargar», no
    // «Sin valor justo».
    expect(result.current.signals?.fairValues).toEqual({});
  });

  it('un fallo de UNA mitad no marca la otra: fairValuesFailed=true con DCA sano', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          data: { ...SIGNALS, fairValues: {}, fairValuesFailed: true, dca: { UBER: { level: 2, label: 'Zona de compra', forming: false, signalDate: '2026-12-01', color: null, fg: null } } },
          error: null,
        }),
      }),
    );
    const { result } = renderHook(() => useHoldingSignalsState(['UBER']));
    await waitFor(() => expect(result.current.signals).not.toBeNull());
    expect(result.current.fairValuesFailed).toBe(true);
    expect(result.current.dcaFailed).toBe(false);
    expect(result.current.signals?.dca?.UBER?.level).toBe(2);
  });
});
