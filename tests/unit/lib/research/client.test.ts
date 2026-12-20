import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/research-identity', () => ({
    normalizeResearchBody: vi.fn(async (body: unknown) => ({ body, contentType: typeof body === 'string' ? 'application/json' : null })),
    researchIdentityHeaders: vi.fn(async () => ({ 'x-research-user': 'u1' })),
}));

import { jsonBody, requestSignal, researchRequest, researchTimeoutFor, RESEARCH_TIMEOUTS } from '@/lib/research/client';

const res = (status: number, body?: unknown, headers: Record<string, string> = {}) =>
    new Response(body === undefined ? null : JSON.stringify(body), { status, statusText: status === 500 ? 'Server Error' : '', headers });

describe('researchTimeoutFor', () => {
    it('timeoutMs explícito válido manda (truncado); inválido se ignora', () => {
        expect(researchTimeoutFor('/x', 'GET', { timeoutMs: 1234.9 })).toBe(1234);
        expect(researchTimeoutFor('/x', 'GET', { timeoutMs: -5 })).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/x', 'GET', { timeoutMs: NaN })).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('chat POST largo; chat GET normal', () => {
        expect(researchTimeoutFor('/api/chat', 'post')).toBe(RESEARCH_TIMEOUTS.CHAT_MS);
        expect(researchTimeoutFor('/api/chat', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('corridas del screener: POST de 50 s; el resto de rutas del screener no', () => {
        expect(RESEARCH_TIMEOUTS.SCREENER_RUN_MS).toBe(50_000);
        expect(researchTimeoutFor('/api/screeners/run', 'POST')).toBe(RESEARCH_TIMEOUTS.SCREENER_RUN_MS);
        expect(researchTimeoutFor('/api/screeners/screens/7/run', 'post')).toBe(RESEARCH_TIMEOUTS.SCREENER_RUN_MS);
        expect(researchTimeoutFor('/api/screeners/run', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/screeners/screens', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/screeners/metric-coverage', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('corrida del embudo ProPicks: POST de 50 s; las lecturas GET no', () => {
        expect(RESEARCH_TIMEOUTS.PROPPICKS_RUN_MS).toBe(50_000);
        expect(researchTimeoutFor('/api/propicks/runs', 'POST')).toBe(RESEARCH_TIMEOUTS.PROPPICKS_RUN_MS);
        expect(researchTimeoutFor('/api/propicks/runs', 'post')).toBe(RESEARCH_TIMEOUTS.PROPPICKS_RUN_MS);
        expect(researchTimeoutFor('/api/propicks/runs?limit=5', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/propicks/runs/12', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/propicks/runs/12', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('sincronizacion de dividendos: POST de 50 s; las lecturas no', () => {
        expect(RESEARCH_TIMEOUTS.DIVIDENDS_SYNC_MS).toBe(50_000);
        expect(researchTimeoutFor('/api/portfolio/dividends/sync', 'POST')).toBe(RESEARCH_TIMEOUTS.DIVIDENDS_SYNC_MS);
        expect(researchTimeoutFor('/api/portfolio/dividends/sync', 'post')).toBe(RESEARCH_TIMEOUTS.DIVIDENDS_SYNC_MS);
        expect(researchTimeoutFor('/api/portfolio/dividends', 'GET')).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/portfolio/dividends/sync/extra', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('escaneo de insiders solo en GET', () => {
        expect(researchTimeoutFor('/api/insider/signals?x=1', 'GET')).toBe(RESEARCH_TIMEOUTS.INSIDER_SCAN_MS);
        expect(researchTimeoutFor('/api/insider/signals', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('deep value y radar: 30 s aunque el caller pida fast (A15, amplificador A11)', () => {
        expect(RESEARCH_TIMEOUTS.DEEP_VALUE_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/propicks/deep-value?pb_max=1&limit=50', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.DEEP_VALUE_MS);
        expect(researchTimeoutFor('/api/propicks/deep-value/radar?regions=us', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.DEEP_VALUE_MS);
        expect(researchTimeoutFor('/api/propicks/deep-value', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/propicks/deep-value-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
    });
    it('joyas: embudo completo, 50 s aunque el caller pida fast (A17)', () => {
        expect(RESEARCH_TIMEOUTS.PROPPICKS_GEMS_MS).toBe(50_000);
        expect(researchTimeoutFor('/api/propicks/gems?limit=20', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.PROPPICKS_GEMS_MS);
        expect(researchTimeoutFor('/api/propicks/gems', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/propicks/gems-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
    });
    it('radar de oportunidades y backtest DCA: 30 s aunque el caller pida fast (A20)', () => {
        expect(RESEARCH_TIMEOUTS.RADAR_OPPORTUNITIES_MS).toBe(30_000);
        expect(RESEARCH_TIMEOUTS.DCA_BACKTEST_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/propicks/radar/opportunities?page=1', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.RADAR_OPPORTUNITIES_MS);
        expect(researchTimeoutFor('/api/propicks/radar/opportunities', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/propicks/radar/opportunities-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/backtest?base=100', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.DCA_BACKTEST_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/backtest', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/card', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('lista DCA e hit-rates: 30 s; card de un ticker y manual-runs: global', () => {
        expect(RESEARCH_TIMEOUTS.DCA_SIGNALS_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/watchlist/dca-signals', 'GET')).toBe(RESEARCH_TIMEOUTS.DCA_SIGNALS_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals?x=1', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.DCA_SIGNALS_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/MSFT/hit-rates', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.DCA_SIGNALS_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        // Card de un ticker: presupuesto global, no el de la lista.
        expect(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/card', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/NVDA/card?x=1', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/BRK.B/card', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        // Sondeo ligero de la evaluación manual, con o sin id.
        expect(researchTimeoutFor('/api/watchlist/dca-signals/manual-runs/7', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/manual-runs', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/watchlist/dca-signals/manual-runs?x=1', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        // Ruta vecina que no es la lista: no hereda el presupuesto pesado.
        expect(researchTimeoutFor('/api/watchlist/dca-signals-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
    });
    it('rutas rápidas de portada/cartera solo en GET; fast=true también', () => {
        expect(researchTimeoutFor('/api/portfolio/summary', 'GET')).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/watchlist', 'GET')).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/portfolio/transactions', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/otra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/propicks/track-record', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.TRACK_RECORD_MS);
        expect(researchTimeoutFor('/api/propicks/track-record-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/thesis-track-record', 'GET')).toBe(RESEARCH_TIMEOUTS.THESIS_TRACK_RECORD_MS);
        expect(researchTimeoutFor('/api/decision-ledger?limit=50', 'GET')).toBe(RESEARCH_TIMEOUTS.THESIS_TRACK_RECORD_MS);
        expect(researchTimeoutFor('/api/otra', 'POST', { fast: true })).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('veredictos de Estrategia: 30 s en GET aunque pida fast; la corrida y vecinas no', () => {
        expect(RESEARCH_TIMEOUTS.STRATEGY_LAB_VERDICTS_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/strategy-lab/verdicts?limit=20', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.STRATEGY_LAB_VERDICTS_MS);
        expect(researchTimeoutFor('/api/strategy-lab/verdicts', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/strategy-lab/verdicts-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/strategy-lab/runs', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('riesgo y nota de calidad: 30 s en GET aunque pida fast; rutas vecinas no', () => {
        expect(RESEARCH_TIMEOUTS.RISK_DASHBOARD_MS).toBe(30_000);
        expect(RESEARCH_TIMEOUTS.CALCULATED_METRICS_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/risk/dashboard', 'GET')).toBe(RESEARCH_TIMEOUTS.RISK_DASHBOARD_MS);
        expect(researchTimeoutFor('/api/risk/dashboard?x=1', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.RISK_DASHBOARD_MS);
        expect(researchTimeoutFor('/api/risk/dashboard', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/risk/dashboard-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/companies/AAPL/metrics/calculated', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.CALCULATED_METRICS_MS);
        expect(researchTimeoutFor('/api/companies/BRK.B/metrics/calculated?limit=200', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.CALCULATED_METRICS_MS);
        expect(researchTimeoutFor('/api/companies/AAPL/metrics/calculated', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/companies/AAPL/metrics/refresh', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/companies/AAPL/metrics/calculated/extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
    });
    it('snapshot de ficha: 30 s aunque pida fast; lote y refresh fuera', () => {
        expect(RESEARCH_TIMEOUTS.COMPANY_SNAPSHOT_MS).toBe(30_000);
        expect(researchTimeoutFor('/api/companies/ASTS/snapshot', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.COMPANY_SNAPSHOT_MS);
        expect(researchTimeoutFor('/api/companies/BRK.B/snapshot?x=1', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.COMPANY_SNAPSHOT_MS);
        expect(researchTimeoutFor('/api/companies/snapshots?tickers=AAPL', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/companies/ASTS/snapshot/refresh', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('inversores: presupuesto propio en GET aunque pida fast (frío 23,2 s medido)', () => {
        expect(researchTimeoutFor('/api/investors', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.INVESTORS_MS);
        expect(researchTimeoutFor('/api/investors/buffett', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.INVESTORS_MS);
        expect(researchTimeoutFor('/api/investors/buffett/portfolio', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.INVESTORS_MS);
        expect(researchTimeoutFor('/api/investors/most-bought', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.INVESTORS_MS);
        expect(researchTimeoutFor('/api/investors-extra', 'GET', { fast: true })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS);
        expect(researchTimeoutFor('/api/investors', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
});

describe('requestSignal', () => {
    it('sin señal externa: solo el timeout', () => {
        expect(requestSignal(null, 10_000).aborted).toBe(false);
    });
    it('la señal externa ya abortada aborta la combinada', () => {
        const c = new AbortController();
        c.abort(new Error('adios'));
        expect(requestSignal(c.signal, 10_000).aborted).toBe(true);
    });
    it('abortar después propaga', () => {
        const c = new AbortController();
        const s = requestSignal(c.signal, 10_000);
        expect(s.aborted).toBe(false);
        c.abort();
        expect(s.aborted).toBe(true);
    });
});

describe('researchRequest', () => {
    let fetchMock: ReturnType<typeof vi.fn>;
    beforeEach(() => { fetchMock = vi.fn(); vi.stubGlobal('fetch', fetchMock); });
    afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

    it('GET ok devuelve el JSON, añade identidad y no usa caché', async () => {
        fetchMock.mockResolvedValueOnce(res(200, { a: 1 }));
        await expect(researchRequest('/api/x')).resolves.toEqual({ a: 1 });
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toMatch(/\/api\/x$/);
        expect(init.cache).toBe('no-store');
        expect((init.headers as Headers).get('x-research-user')).toBe('u1');
    });
    it('POST con cuerpo JSON fija Content-Type; uno propio se respeta', async () => {
        fetchMock.mockImplementation(async () => res(200, {}));
        await researchRequest('/api/x', { method: 'POST', body: jsonBody({ q: 1 }) });
        expect((fetchMock.mock.calls[0][1].headers as Headers).get('Content-Type')).toBe('application/json');
        await researchRequest('/api/x', { method: 'POST', body: '{}', headers: { 'Content-Type': 'text/custom' } });
        expect((fetchMock.mock.calls[1][1].headers as Headers).get('Content-Type')).toBe('text/custom');
    });
    it('204 devuelve undefined sin parsear', async () => {
        fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
        await expect(researchRequest('/api/x', { method: 'DELETE' })).resolves.toBeUndefined();
    });
    it('error HTTP: AppError con el detalle del backend y el código de estado', async () => {
        fetchMock.mockResolvedValueOnce(res(422, { detail: [{ loc: ['body', 'quantity'] }] }));
        await expect(researchRequest('/api/x', { method: 'POST', body: '{}' })).rejects.toMatchObject({
            name: 'AppError',
            code: 'RESEARCH_API_ERROR',
            statusCode: 422,
            // Presentación traducida; el código crudo viaja en cause.
            message: expect.stringContaining('cantidad'),
            cause: expect.objectContaining({ validationFields: ['quantity'] }),
        });
    });
    it('error HTTP con cuerpo no JSON: cae a "estado texto"', async () => {
        fetchMock.mockResolvedValueOnce(new Response('<html>', { status: 500, statusText: 'Server Error' }));
        await expect(researchRequest('/api/x')).rejects.toMatchObject({ message: '500 Server Error', statusCode: 500 });
    });
    it('fallo de red: ExternalAPIError que no filtra el error interno en el mensaje', async () => {
        fetchMock.mockRejectedValueOnce(new TypeError('ECONNREFUSED 10.0.0.5'));
        const err: any = await researchRequest('/api/x').catch((e: unknown) => e);
        expect(err.name).toBe('ExternalAPIError');
        expect(err.message).toContain('fetch fallido');
        expect(err.message).not.toContain('10.0.0.5');
    });
    it('timeout y cancelación se distinguen en el mensaje', async () => {
        // GET con timeout agota su reintento único: el mensaje sigue siendo el del timeout.
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        expect(((await researchRequest('/api/x', { timeoutMs: 777 }).catch((e: unknown) => e)) as Error).message).toContain('timeout de 777 ms');
        fetchMock.mockClear();
        fetchMock.mockRejectedValueOnce(new DOMException('a', 'AbortError'));
        expect(((await researchRequest('/api/x').catch((e: unknown) => e)) as Error).message).toContain('cancelado por el llamador');
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('timeout en GET reintenta una vez y se cura: el dato llega sin falsa alarma', async () => {
        // Arranque en frío del motor (~10 s) contra el presupuesto rápido (8 s):
        // el primer intento corta a los 8 s y el segundo ya responde.
        vi.useFakeTimers();
        fetchMock.mockRejectedValueOnce(new DOMException('t', 'TimeoutError')).mockResolvedValueOnce(res(200, { ok: true }));
        const p = researchRequest('/api/portfolio/summary');
        await vi.advanceTimersByTimeAsync(1100);
        await expect(p).resolves.toEqual({ ok: true });
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    it('al agotar el presupuesto de Noticias aborta la lectura sin pedir una segunda página ni fabricar un vacío', async () => {
        vi.useFakeTimers();
        const abort = new AbortController();
        const timer = vi.spyOn(AbortSignal, 'timeout').mockImplementation(ms => {
            setTimeout(() => abort.abort(new DOMException('t', 'TimeoutError')), ms);
            return abort.signal;
        });
        fetchMock.mockImplementation((_url, { signal }: RequestInit) => new Promise((_resolve, reject) => {
            if (signal?.aborted) reject(signal.reason);
            else signal?.addEventListener('abort', () => reject(signal.reason), { once: true });
        }));
        try {
            const result = researchRequest('/api/news?lane=empresa&ticker=MSFT&limit=11').catch(error => error);
            await vi.advanceTimersByTimeAsync(RESEARCH_TIMEOUTS.GLOBAL_MS - 1);
            expect(abort.signal.aborted).toBe(false);
            expect(fetchMock).toHaveBeenCalledTimes(1);
            await vi.advanceTimersByTimeAsync(1_001);
            expect(abort.signal.aborted).toBe(true);
            expect(await result).toMatchObject({ name: 'ExternalAPIError' });
            expect(fetchMock).toHaveBeenCalledTimes(1);
        } finally {
            timer.mockRestore();
        }
    });
    it('las rutas de detalle de una noticia conservan el reintento de lectura normal', async () => {
        vi.useFakeTimers();
        fetchMock.mockRejectedValueOnce(new DOMException('t', 'TimeoutError')).mockResolvedValueOnce(res(200, { ok: true }));
        const result = researchRequest('/api/news/42/second-order');
        await vi.advanceTimersByTimeAsync(1100);
        await expect(result).resolves.toEqual({ ok: true });
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    it('card DCA de un ticker y manual-runs conservan el reintento global', async () => {
        vi.useFakeTimers();
        for (const path of ['/api/watchlist/dca-signals/NVDA/card', '/api/watchlist/dca-signals/manual-runs/7']) {
            fetchMock.mockClear();
            fetchMock.mockRejectedValueOnce(new DOMException('t', 'TimeoutError')).mockResolvedValueOnce(res(200, { ok: true }));
            const result = researchRequest(path);
            await vi.advanceTimersByTimeAsync(1100);
            await expect(result).resolves.toEqual({ ok: true });
            expect(fetchMock).toHaveBeenCalledTimes(2);
        }
    });
    it('timeout en POST NO reintenta (no duplicar operaciones)', async () => {
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        await expect(researchRequest('/api/x', { method: 'POST', body: '{}' })).rejects.toMatchObject({ name: 'ExternalAPIError' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('timeout en lectura pesada (deep-value/insider) NO reintenta: no apilar trabajo en el motor (A14/A11)', async () => {
        for (const path of ['/api/propicks/deep-value?pb_max=1&limit=50', '/api/insider/signals?days=90', '/api/propicks/radar/opportunities?page=1', '/api/watchlist/dca-signals', '/api/watchlist/dca-signals/MSFT/hit-rates', '/api/watchlist/dca-signals/NVDA/backtest?base=100', '/api/propicks/unified', '/api/propicks/track-record', '/api/thesis-track-record', '/api/decision-ledger?limit=50', '/api/risk/dashboard', '/api/companies/AAPL/metrics/calculated', '/api/companies/ASTS/snapshot', '/api/valuation/ASTS', '/api/companies/ASTS/long-term-model', '/api/companies/ASTS/novedades?days=14', '/api/companies/ASTS/changes-since?since=2026-12-01T00:00:00Z', '/api/companies/ASTS/extended-quote']) {
            fetchMock.mockClear();
            fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
            await expect(researchRequest(path, { fast: true })).rejects.toMatchObject({ name: 'ExternalAPIError' });
            expect(fetchMock).toHaveBeenCalledTimes(1);
        }
    });
    it('dos timeouts seguidos: error y solo 2 llamadas (un reintento como mucho)', async () => {
        vi.useFakeTimers();
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        const p = researchRequest('/api/x', { timeoutMs: 5000 });
        const assertion = expect(p).rejects.toMatchObject({ name: 'ExternalAPIError' });
        await vi.advanceTimersByTimeAsync(1100);
        await assertion;
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    it('caller ya en el presupuesto de página (60 s): NO reintenta (nunca supera el techo de Vercel)', async () => {
        // getMarketThemes/getMoneyFlow usan timeoutMs 60_000: 60+1+8 = 69 s
        // superaría el maxDuration efectivo de 60 s y Vercel devolvería un 504 crudo.
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        await expect(researchRequest('/api/x', { timeoutMs: 60_000 })).rejects.toMatchObject({ name: 'ExternalAPIError' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('señal del llamador ya abortada: NO reintenta y falla sin esperar el backoff', async () => {
        // Sin la guarda en retryableTimeout, el error tardaría 1 s (backoff) en salir.
        vi.useFakeTimers();
        const controller = new AbortController();
        controller.abort();
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        let settled = false;
        const p = researchRequest('/api/x', { signal: controller.signal }).catch((e: unknown) => { settled = true; return e; });
        await vi.advanceTimersByTimeAsync(0);
        const err = await p;
        expect(settled).toBe(true);
        expect(err).toMatchObject({ name: 'ExternalAPIError' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('abort durante el backoff: no hay segundo intento', async () => {
        vi.useFakeTimers();
        const controller = new AbortController();
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        const p = researchRequest('/api/x', { signal: controller.signal });
        const assertion = expect(p).rejects.toMatchObject({ name: 'ExternalAPIError' });
        await vi.advanceTimersByTimeAsync(500);
        controller.abort();
        await vi.advanceTimersByTimeAsync(600);
        await assertion;
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('el mensaje final nombra el presupuesto del intento que agotó (el del reintento, no el original)', async () => {
        vi.useFakeTimers();
        fetchMock.mockRejectedValue(new DOMException('t', 'TimeoutError'));
        const p = researchRequest('/api/x', { timeoutMs: 30_000 });
        const assertion = expect(p).rejects.toThrow('timeout de 8000 ms');
        await vi.advanceTimersByTimeAsync(1100);
        await assertion;
    });
    it('el segundo intento queda acotado a 8 s aunque el presupuesto sea mayor', async () => {
        vi.useFakeTimers();
        const timeoutSpy = vi.spyOn(AbortSignal, 'timeout');
        fetchMock.mockRejectedValueOnce(new DOMException('t', 'TimeoutError')).mockResolvedValueOnce(res(200, { ok: true }));
        const p = researchRequest('/api/x', { timeoutMs: 30_000 });
        await vi.advanceTimersByTimeAsync(1100);
        await expect(p).resolves.toEqual({ ok: true });
        expect(timeoutSpy).toHaveBeenLastCalledWith(8000);
        timeoutSpy.mockRestore();
    });
    it('429 en GET reintenta una vez tras Retry-After', async () => {
        vi.useFakeTimers();
        fetchMock.mockResolvedValueOnce(res(429, {}, { 'Retry-After': '2' })).mockResolvedValueOnce(res(200, { ok: true }));
        const p = researchRequest('/api/x', { timeoutMs: 30_000 });
        await vi.advanceTimersByTimeAsync(2100);
        await expect(p).resolves.toEqual({ ok: true });
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    it('429 en POST NO reintenta (no duplicar operaciones)', async () => {
        fetchMock.mockResolvedValueOnce(res(429, { detail: 'límite' }, { 'Retry-After': '0' }));
        await expect(researchRequest('/api/x', { method: 'POST', body: '{}' })).rejects.toMatchObject({ statusCode: 429, message: 'límite' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    it('429 sin presupuesto restante para esperar no reintenta', async () => {
        fetchMock.mockResolvedValueOnce(res(429, {}, { 'Retry-After': '5' }));
        await expect(researchRequest('/api/x', { timeoutMs: 1000 })).rejects.toMatchObject({ statusCode: 429 });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
});
