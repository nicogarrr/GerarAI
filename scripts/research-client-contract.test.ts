/**
 * Contrato de research: timeout configurable y degradación independiente.
 *
 * Ejecución: node --experimental-strip-types --test scripts/research-client-contract.test.ts
 * No toca la red: fetch, identidad y OpenAPI se sustituyen por stubs locales.
 */
import { describe, it, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register('./research-client-contract.loader.mjs', import.meta.url);

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
const { researchRequest, researchTimeoutFor, RESEARCH_TIMEOUTS } = await import('../lib/research/client.ts');
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
const { getResearchThesisWorkspace } = await import('../lib/actions/research.actions.ts');

const originalFetch = globalThis.fetch;
const originalEnv = { ...process.env };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function restoreEnv(): void {
  for (const key of ['FMP_BACKEND_URL', 'RESEARCH_AUTH_SECRET']) {
    if (originalEnv[key] === undefined) delete process.env[key];
    else process.env[key] = originalEnv[key];
  }
}

describe('researchRequest: timeout configurable', () => {
  beforeEach(() => {
    process.env.FMP_BACKEND_URL = 'http://127.0.0.1:8001';
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    restoreEnv();
  });

  it('usa el timeout global sensato por defecto (15s)', async () => {
    let seenSignal: AbortSignal | undefined;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      seenSignal = init?.signal as AbortSignal;
      return jsonResponse({ ok: true });
    }) as typeof fetch;

    await researchRequest<{ ok: boolean }>('/api/contract');
    assert.ok(seenSignal, 'debe enviar AbortSignal');
    assert.equal(RESEARCH_TIMEOUTS.GLOBAL_MS, 15_000);
    assert.equal(RESEARCH_TIMEOUTS.GET_FAST_MS, 8_000);
    assert.equal(RESEARCH_TIMEOUTS.INSIDER_SCAN_MS, 30_000);
    assert.equal(RESEARCH_TIMEOUTS.PROPPICKS_RUN_MS, 50_000);
    assert.equal(researchTimeoutFor('/api/insider/signals?ticker=MSFT', 'GET', { fast: true }), 30_000);
    assert.equal(researchTimeoutFor('/api/propicks/runs', 'POST'), 50_000);
  });

  it('respeta timeout explícito y el signal externo', async () => {
    const signals: AbortSignal[] = [];
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      signals.push(init?.signal as AbortSignal);
      return jsonResponse({ ok: true });
    }) as typeof fetch;
    const external = new AbortController().signal;
    await researchRequest('/api/contract', { signal: external, timeoutMs: 1 });
    assert.notEqual(signals[0], external);
    assert.equal(signals[0]?.aborted, false);
    assert.equal(researchTimeoutFor('/api/contract', 'GET', { timeoutMs: 1 }), 1);
  });

  it('convierte un timeout en mensaje de reintento accionable', async () => {
    globalThis.fetch = (async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
      throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
    }) as typeof fetch;

    await assert.rejects(
      researchRequest('/api/contract', { timeoutMs: 1 }),
      /timeout de 1 ms.*reintenta en unos segundos/,
    );
  });

  it('reintenta una vez tras un timeout propio por defecto', async () => {
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
    }) as typeof fetch;

    await assert.rejects(researchRequest('/api/contract', { timeoutMs: 4_000 }), /timeout de/);
    assert.equal(calls, 2);
  });

  it('retryOnTimeout:false no reenvia la lectura tras un timeout', async () => {
    let calls = 0;
    const budgets: number[] = [];
    globalThis.fetch = (async () => {
      calls += 1;
      throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
    }) as typeof fetch;

    const started = Date.now();
    await assert.rejects(
      researchRequest('/api/contract', { timeoutMs: 4_000, retryOnTimeout: false }),
      /timeout de 4000 ms.*reintenta en unos segundos/,
    );
    budgets.push(Date.now() - started);
    assert.equal(calls, 1);
    assert.ok(budgets[0] < 900, 'sin espera de backoff');
  });

  it('alertas y DCA tienen presupuesto propio de 30s sin reintento de timeout', async () => {
    assert.equal(RESEARCH_TIMEOUTS.ALERTS_MS, 30_000);
    assert.equal(RESEARCH_TIMEOUTS.DCA_SIGNALS_MS, 30_000);
    assert.equal(researchTimeoutFor('/api/alerts/inbox?limit=15&offset=0', 'GET'), 30_000);
    assert.equal(researchTimeoutFor('/api/alerts?limit=3', 'GET', { fast: true }), 30_000);
    assert.equal(researchTimeoutFor('/api/alerts/open-count', 'GET'), 30_000);
    assert.equal(researchTimeoutFor('/api/watchlist/dca-signals', 'GET'), 30_000);
    assert.equal(researchTimeoutFor('/api/watchlist/dca-signals/MSFT/hit-rates', 'GET'), 30_000);
    // Lecturas ligeras fuera del presupuesto pesado: global con reintento.
    assert.equal(researchTimeoutFor('/api/alerts/telegram-status', 'GET'), 15_000);
    assert.equal(researchTimeoutFor('/api/watchlist/dca-signals/manual-runs/7', 'GET'), 15_000);
    assert.equal(researchTimeoutFor('/api/watchlist/dca-signals/manual-runs', 'GET'), 15_000);
    assert.equal(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/card', 'GET'), 15_000);
    // El timeout de la bandeja NO se reenvía: una sola ejecución en el motor.
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
    }) as typeof fetch;
    await assert.rejects(
      researchRequest('/api/alerts/inbox?limit=15&offset=0'),
      /timeout de 30000 ms/,
    );
    assert.equal(calls, 1);
  });

  it('retryOnTimeout no se envia al backend ni afecta a lecturas con exito', async () => {
    let seen: RequestInit | undefined;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      seen = init;
      return jsonResponse({ ok: true });
    }) as typeof fetch;

    const value = await researchRequest<{ ok: boolean }>('/api/contract', { timeoutMs: 4_000, retryOnTimeout: false });
    assert.deepEqual(value, { ok: true });
    assert.equal((seen as Record<string, unknown>).retryOnTimeout, undefined);
  });

  it('usa 8s por defecto en GET de home/portfolio y permite override', async () => {
    let seenSignal: AbortSignal | undefined;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      seenSignal = init?.signal as AbortSignal;
      return jsonResponse({ ok: true });
    }) as typeof fetch;
    await researchRequest('/api/market/indices', { fast: true });
    assert.ok(seenSignal?.aborted === false);
    assert.equal(RESEARCH_TIMEOUTS.GET_FAST_MS, 8_000);
  });
});

describe('getResearchThesisWorkspace: fallos opcionales no tumban el workspace', () => {
  beforeEach(() => {
    process.env.FMP_BACKEND_URL = 'http://127.0.0.1:8001';
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    restoreEnv();
  });

  it('degrada con partial y conserva los endpoints que sí respondieron', async () => {
    const calls: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const path = new URL(String(input)).pathname;
      calls.push(path);
      if (path.endsWith('/sections') || path.endsWith('/change-preview')) {
        throw new Error('optional fetch timed out');
      }
      if (path.endsWith('/latest')) return jsonResponse({ id: 7, thesis_markdown: 'Tesis' });
      if (path.endsWith('/versions')) return jsonResponse([{ id: 7 }]);
      if (path.includes('/memory/claims')) return jsonResponse([{ id: 2 }]);
      return jsonResponse({ count: 0, history: [] });
    }) as typeof fetch;

    const result = await getResearchThesisWorkspace('AAPL');
    assert.equal(result.partial, true);
    assert.equal(result.errors.length, 2);
    assert.deepEqual(result.sections, []);
    assert.equal(result.changePreview, null);
    assert.equal(result.thesis?.id, 7);
    assert.equal(result.history.length, 1);
    assert.equal(result.claims.length, 1);
    // Change-preview es la sexta capa, opcional como sections. No se
    // recuperan las retiradas graph y red-team ni se repiten peticiones.
    assert.deepEqual(calls.slice().sort(), [
      '/api/thesis/AAPL/latest', '/api/thesis/AAPL/versions', '/api/memory/claims',
      '/api/memory/thesis/AAPL/sections', '/api/thesis/AAPL/history',
      '/api/thesis/AAPL/change-preview',
    ].sort());
    assert.ok(!calls.some((path) => path.endsWith('/graph') || path.includes('red-team')));
    assert.ok(!('graph' in result) && !('redTeam' in result));
  });
});

// Use the real client through the same Node loader as the full guard bundle.
it('preserves the final 429 Retry-After for the manual cooldown', async () => {
  const saved = globalThis.fetch;
  try {
    globalThis.fetch = (async () => new Response(JSON.stringify({ detail: 'Rate limit exceeded' }), {
      status: 429, headers: { 'content-type': 'application/json', 'retry-after': '120' },
    })) as typeof fetch;
    await assert.rejects(researchRequest('/api/contract', { method: 'POST', body: '{}' }),
      (error: unknown) => {
        const limited = error as { statusCode?: number; cause?: { retryAfterSeconds?: number } };
        assert.equal(limited.statusCode, 429);
        assert.equal(limited.cause?.retryAfterSeconds, 120);
        return true;
      });
  } finally {
    globalThis.fetch = saved;
  }
});
