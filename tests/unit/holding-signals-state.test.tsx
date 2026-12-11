import { renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { useHoldingSignalsState } from '@/components/portfolio/HoldingSignals';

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
    expect(result.current.failed).toBe(false);
    expect(result.current.signals?.fairValues.UBER?.value).toBe(164.69);
  });

  it('distingue el fallo de lectura de «no hay valor justo»: failed=true y señales vacías', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('backend down')));
    const { result } = renderHook(() => useHoldingSignalsState(['UBER', 'BN']));
    await waitFor(() => expect(result.current.signals).not.toBeNull());
    expect(result.current.failed).toBe(true);
    // Vacías pero marcadas como fallo: la UI dice «no se pudo cargar», no
    // «Sin valor justo» (auditoría 8, hallazgo 3).
    expect(result.current.signals?.fairValues).toEqual({});
  });
});
